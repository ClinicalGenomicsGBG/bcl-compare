#!/usr/bin/env python3

import argparse
import json
from pathlib import Path
from collections import defaultdict


def load_tile_qualities(run_dir):
    tile_stats = defaultdict(list)
    
    for json_file in (run_dir / "results").glob("*.json"):
        with open(json_file) as f:
            results = json.load(f)

        for tile, stats in results["quality"].items():
            tile_stats[tile].append(stats["mean_quality"])

    return tile_stats


def color_dot(mean, min_q=35.0, max_q=36.0):
    # Clamp to range
    mean = max(min_q, min(max_q, mean))

    t = (mean - min_q) / (max_q - min_q)

    red = int(255 * (1 - t))
    green = int(255 * t)

    return f"\033[38;2;{red};{green};0m●\033[0m"


def print_qualities(tile_qualities, print_values=False):
    for swath in (1, 2, 3):
        print(f"\033[1;34m--- Swath {swath} ---\033[0m")
        for tile_no in range(1, 29):
            dots = []
            values = []

            for lane in range(1, 5):
                for surface in (1, 2):
                    key = f"{lane}:{surface}{swath}{tile_no:02d}"

                    if key in tile_qualities:
                        vals = tile_qualities[key]
                        mean = sum(vals) / len(vals)

                        dots.append(color_dot(mean))
                        values.append(f"{mean:5.2f}")
                    else:
                        dots.append(" ")
                        values.append("  NA ")
            if print_values:
                print(f"{' ' + ' '.join(dots)}   {' '.join(values)}")
            else:
                print(f' ' + ' '.join(dots))


def print_stats(tile_qualities):
    tile_means = {
        tile: sum(values) / len(values)
        for tile, values in tile_qualities.items()
    }

    lowest = min(tile_means.items(), key=lambda x: x[1])
    highest = max(tile_means.items(), key=lambda x: x[1])
    mean = sum(tile_means.values()) / len(tile_means)

    print(f"\n------------------------------------")
    print(f"Mean quality: {mean:.2f}")
    print(f"Lowest tile : {lowest[0]:>7}  {lowest[1]:.2f}")
    print(f"Highest tile: {highest[0]:>7}  {highest[1]:.2f}")
    print(f"Difference  : {highest[1] - lowest[1]:.2f}")
    print()


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Visualize per-tile mean quality scores from sequencing run results. "
            "Displays a color-coded overview of tile quality across lanes, surfaces "
            "and swaths, along with summary statistics. Optionally prints the "
            "mean quality value for each tile."
        )
    )
    parser.add_argument("-r", "--run_dir", type=Path, help="Directory containing the results folder from bcl-compare.",)
    parser.add_argument("-p", "--print_values", default=False, action="store_true", help="Print mean quality values alongside the color-coded tile overview.")

    args = parser.parse_args()

    tile_qualities = load_tile_qualities(args.run_dir)

    print_qualities(tile_qualities, args.print_values)
    print_stats(tile_qualities)

if __name__ == "__main__":
    main()
