import argparse
import csv
from pathlib import Path
import random
import time

from lpm import BinaryTrieLPM, LinearLPM, Route, parse_cidr

def load_routes(csv_path: Path) -> list[Route]:
    routes: list[Route] = []
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            routes.append(
                Route(
                    prefix=row["prefix"].strip(),
                    next_hop=row["next_hop"].strip(),
                    interface=row["interface"].strip(),
                )
            )
    return routes

def generate_query_ips(routes: list[Route], count: int, seed: int) -> list[int]:
    rng = random.Random(seed)
    hit_count = count * 6 // 10
    queries: list[int] = []
    for _ in range(hit_count):
        route = rng.choice(routes)
        net_int, _, plen = parse_cidr(route.prefix)
        host_max = (1 << (32 - plen)) - 1
        queries.append(net_int | (rng.randint(0, host_max) if host_max else 0))
    while len(queries) < count:
        queries.append((rng.randint(20, 120) << 24) | rng.randint(1, 0xFFFFFE))
    rng.shuffle(queries)
    return queries

def benchmark_size(
    routes: list[Route],
    query_ips: list[int],
    trie_repeats: int,
) -> dict[str, float | int]:
    t0 = time.perf_counter()
    linear = LinearLPM()
    for r in routes:
        linear.insert(r.prefix, r)
    linear_build_ms = (time.perf_counter() - t0) * 1e3

    t0 = time.perf_counter()
    trie = BinaryTrieLPM()
    for r in routes:
        trie.insert(r.prefix, r)
    trie_build_ms = (time.perf_counter() - t0) * 1e3

    for ip_int in query_ips[:200]:
        if linear.lookup(ip_int) != trie.lookup(ip_int):
            raise AssertionError(f"Lookup mismatch for IP int {ip_int}")

    linear_lookup = linear.lookup
    t0 = time.perf_counter()
    for ip_int in query_ips:
        linear_lookup(ip_int)
    linear_elapsed = time.perf_counter() - t0

    trie_lookup = trie.lookup
    t0 = time.perf_counter()
    for _ in range(trie_repeats):
        for ip_int in query_ips:
            trie_lookup(ip_int)
    trie_elapsed = (time.perf_counter() - t0) / trie_repeats

    n_queries = len(query_ips)
    linear_us = (linear_elapsed / n_queries) * 1e6
    trie_us = (trie_elapsed / n_queries) * 1e6
    stats = trie.stats()
    return {
        "routes": len(routes),
        "trie_nodes": stats["nodes"],
        "trie_max_depth": stats["max_depth"],
        "linear_build_ms": linear_build_ms,
        "trie_build_ms": trie_build_ms,
        "linear_us": linear_us,
        "trie_us": trie_us,
        "linear_qps": n_queries / linear_elapsed,
        "trie_qps": n_queries / trie_elapsed,
        "speedup": linear_us / trie_us if trie_us > 0 else 0.0,
    }

def print_table(results: list[dict[str, float | int]]) -> None:
    header = (
        f"{'Routes':>8} | {'Trie Nodes':>10} | {'Linear (µs)':>11} | "
        f"{'Trie (µs)':>10} | {'Speedup':>9} | {'Build Lin/Trie (ms)':>19}"
    )
    print(header)
    print("-" * len(header))
    for r in results:
        build_str = f"{r['linear_build_ms']:.1f} / {r['trie_build_ms']:.1f}"
        print(
            f"{r['routes']:>8d} | {r['trie_nodes']:>10d} | {r['linear_us']:>11.2f} | "
            f"{r['trie_us']:>10.2f} | {r['speedup']:>8.1f}x | {build_str:>19}"
        )

def save_csv(results: list[dict[str, float | int]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)
    print(f"Saved metrics -> {out_path}")

def save_plot(results: list[dict[str, float | int]], plot_path: Path) -> None:
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skipped plotting (pip install matplotlib).")
        return
    xs = [r["routes"] for r in results]
    lin_ys = [r["linear_us"] for r in results]
    trie_ys = [r["trie_us"] for r in results]
    plot_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4.8))
    ax.plot(xs, lin_ys, marker="o", linewidth=2, label="Linear Search — O(N)")
    ax.plot(xs, trie_ys, marker="s", linewidth=2, label="Binary Trie — O(W)")
    ax.set_title("IPv4 LPM Lookup Latency: Linear Search vs. Binary Trie")
    ax.set_xlabel("Routing Table Size (Number of Prefixes)")
    ax.set_ylabel("Average Lookup Time (µs / lookup)")
    ax.grid(True, linestyle="--", alpha=0.5)
    ax.legend()
    fig.tight_layout()
    fig.savefig(plot_path, dpi=150)
    plt.close(fig)
    print(f"Saved chart -> {plot_path}")

def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Linear Search vs. Binary Trie LPM.")
    parser.add_argument("--csv", type=Path, default=Path("data/routes.csv"))
    parser.add_argument("-q", "--queries", type=int, default=5000, help="Number of destination IPs")
    parser.add_argument("--sizes", type=str, default="1000,2500,5000,7500,10000")
    parser.add_argument("--trie-repeats", type=int, default=10, help="Repeat factor for Trie timing")
    parser.add_argument("-s", "--seed", type=int, default=42)
    parser.add_argument("--out-csv", type=Path, default=None, help="Export results to CSV")
    parser.add_argument("--plot", type=Path, default=None, help="Save latency comparison PNG")
    args = parser.parse_args()

    all_routes = load_routes(args.csv)
    if not all_routes:
        raise SystemExit(f"No routes found in {args.csv}")
    sizes = [n for n in (int(x.strip()) for x in args.sizes.split(",")) if 0 < n <= len(all_routes)]
    if not sizes:
        sizes = [len(all_routes)]
    query_ips = generate_query_ips(all_routes, args.queries, args.seed)
    print(f"Benchmarking {len(query_ips)} IPv4 queries on {args.csv} ({len(all_routes)} routes total)\n")
    results = [benchmark_size(all_routes[:n], query_ips, args.trie_repeats) for n in sizes]
    print_table(results)
    if args.out_csv:
        save_csv(results, args.out_csv)
    if args.plot:
        save_plot(results, args.plot)

if __name__ == "__main__":
    main()