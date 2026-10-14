import argparse
from pathlib import Path
from difflib import SequenceMatcher
import re
import time
import json
import subprocess
from compare_reads import main as compare_reads
import os


class Sample:
    def __init__(self, name):
        self.name = name
        self.bcl2fastq = {}
        self.convert = {}
        self.stats = {}

    def __repr__(self):
        return (self.name)

    def base_match_fraction(self, read):
        stats = self.stats[read]
        comparable = stats["read_count"] - stats["length_diff_count"]

        return stats["base_match_count"] / comparable if comparable else 0

    def qual_match_fraction(self, read):
        stats = self.stats[read]
        comparable = stats["read_count"] - stats["length_diff_count"]

        return stats["qual_match_count"] / comparable if comparable else 0

    def length_diff_fraction(self, read):
        stats = self.stats[read]
        return stats["length_diff_count"] / stats["read_count"] if stats["length_diff_count"] != 0 else 0

    def length_percentages(self, read, source):
        counts = self.stats.get(read, {}).get(
            "length_counts", {}
        ).get(source, {})

        total = sum(counts.values())

        return {
            int(length): count / total * 100
            for length, count in counts.items()
        } if total else {}

    def to_json(self):
        return self.stats.length_diff_reads


def setup_files_and_samples(bcl_dir, convert_dir):
    samples = {}

    for fastq_file in bcl_dir.glob("*.fastq.gz"):
        match = re.match(r"(.+?)_\d{6}_.+?_S\d+_(R[12])_001\.fastq\.gz", fastq_file.name)

        if match:
            sample_name, read = match.groups()

            if sample_name.lower() == "undetermined":
                continue

            if sample_name not in samples:
                samples[sample_name] = Sample(sample_name)
            
            samples[sample_name].bcl2fastq[read] = fastq_file


    for fastq_file in convert_dir.glob("*.fastq.gz"):
        match = re.match(r"(.+?)_S\d+_(R[12])_001\.fastq\.gz", fastq_file.name)
        if match:
            sample_name, read = match.groups()
            
            if sample_name.lower() == "undetermined":
                continue
            
            if sample_name not in samples:
                samples[sample_name] = Sample(sample_name)

            samples[sample_name].convert[read] = fastq_file

    return samples


def process_samples(samples, one_direction):
    samples_dict = {}

    reads = ('R1',) if args.one_direction else ('R1','R2')
    for sample in samples.values():
        for read in reads:
            convert_file = sample.convert.get(read)
            bcl2fastq_file = sample.bcl2fastq.get(read)
            if convert_file and bcl2fastq_file:
                samples_dict[f"{sample}_{read}"] = {
                    "convert": str(convert_file),
                    "bcl2fastq": str(bcl2fastq_file),
                }
            else:
                print(f"Cant find matching {read}-files for {sample}")
    return samples_dict


def run_snakemake(samples_dict, run_dir, n_reads):
 
    with open(f"{args.run_dir}/samples.json", "w") as f:
        json.dump(samples_dict, f, indent=2)

    cluster_args = [
        "qsub",
        "-q", "development.q",
        "-pe", "mpi", "1",
        "-N", "bcl_compare_{wildcards.sample}",
        "-o", str(args.run_dir / "logs" / "{wildcards.sample}.stdout"),
        "-e", str(args.run_dir / "logs" / "{wildcards.sample}.stderr"),
        "run_compare.sh",
    ]
    subprocess.run(
        [
            "snakemake",
            "--jobs", "100",
            "--latency-wait", "60",
            "--cluster", " ".join(cluster_args),
            "--config",
            f"n_reads={n_reads}",
            f"run_dir={run_dir}",
        ],
        check=True,
        )


def finalize_results(run_dir, samples=None):
    if samples is None:
        samples = {}

        for json_file in (run_dir / "results").glob("*.json"):
            sample_name, _ = json_file.stem.rsplit("_", 1)
            samples[sample_name] = Sample(sample_name)

    results = {}

    for json_file in (run_dir / "results").glob("*.json"):
        sample_name, read = json_file.stem.rsplit("_", 1)

        with open(json_file) as f:
            results = json.load(f)

        sample = samples[sample_name]
        sample.stats[read] = results

    return samples


def print_results(samples):
    threshold = 5

    length_data = {
        (sample.name, read): {
            source: sample.length_percentages(read, source)
            for source in ("convert", "bcl2fastq")
        }
        for sample in samples.values()
        for read in ("R1", "R2")
    }

    lengths = sorted(
        {
            length
            for sources in length_data.values()
            for counts in sources.values()
            for length, percentage in counts.items()
            if percentage > threshold
        },
        reverse=True,
    )

    overflow_lengths = [
        length
        for sources in length_data.values()
        for counts in sources.values()
        for length, percentage in counts.items()
        if percentage <= threshold
    ]

    overflow_header = f"<={max(overflow_lengths)}" if overflow_lengths else "Other"
    length_width = 12 * (len(lengths) + 1)

    base_headers = (
        f"{'Sample':<20} {'Read':<5} {'Reads':>10} "
        f"{'Length':>6} {'Diff %':>8} "
        f"{'Compared':>10} "
        f"{'Sequence':>12} {'Seq %':>8} "
        f"{'Quality':>12} {'Qual %':>8} "
    )

    print(
        base_headers
        + f"{'Read length distribution':^{length_width}}"
    )

    length_headers = "".join(f"{length:>12}" for length in lengths)
    length_headers += f"{overflow_header:>12}"

    print(
        f"{'':<20} {'':<5} {'':>10} "
        f"{'diff':>6} {'':>8} "
        f"{'':>10} "
        f"{'match':>12} {'':>8} "
        f"{'match':>12} {'':>8}"
        f"{length_headers}"
    )

    print("-" * (110 + 12 * (len(lengths) + 1)))

    for sample in samples.values():
        for read, stats in sample.stats.items():
            if stats["read_count"] == 0:
                continue

            compared = stats["read_count"] - stats["length_diff_count"]
            diff_fraction = sample.length_diff_fraction(read)

            sources = length_data[(sample.name, read)]
            convert = sources["convert"]
            bcl2fastq = sources["bcl2fastq"]

            length_values = []

            for length in lengths:
                c = convert.get(length, 0)
                b = bcl2fastq.get(length, 0)
                value = f"{c:.0f}%" if abs(c - b) < 0.005 else f"{c:.0f}%/{b:.0f}%"
                length_values.append(f"{value:>12}")

            convert_overflow = sum(
                percentage for length, percentage in convert.items()
                if length not in lengths
            )
            bcl_overflow = sum(
                percentage for length, percentage in bcl2fastq.items()
                if length not in lengths
            )

            overflow_value = (
                f"{convert_overflow:.0f}%"
                if abs(convert_overflow - bcl_overflow) < 0.005
                else f"{convert_overflow:.0f}%/{bcl_overflow:.0f}%"
            )

            print(
                f"{sample.name:<20} "
                f"{read:<5} "
                f"{stats['read_count']:>10} "
                f"{stats['length_diff_count']:>6} "
                f"{'-' if diff_fraction == 0 else f'{diff_fraction:.5%}':>8} "
                f"{compared:>10} "
                f"{stats['base_match_count']:>12} "
                f"{sample.base_match_fraction(read):>8.2%} "
                f"{stats['qual_match_count']:>12} "
                f"{sample.qual_match_fraction(read):>8.2%}"
                + "".join(length_values)
                + f"{overflow_value:>12}"
            )


def save_diff_reads(samples, run_dir):
    data = {
        sample.name: sample.to_json()
        for sample in samples.values()
        if any(
            stats.get("length_diff_reads")
            for stats in sample.stats.values()
        )
    }

    with open(f"{run_dir}/length_diff_reads.json", "w") as f:
        json.dump(data, f, indent=2)


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument("-b", "--bcl2fastq-dir", type=Path, help='Directory with bcl2fastq fastq-files')
    parser.add_argument("-c", "--convert-dir", type=Path, help='Directory with bcl-convert fastq-files')
    parser.add_argument("-o", "--run-dir", type=Path, default=Path.cwd(), help='help="Output directory (default: current working directory)')
    parser.add_argument("-n", "--n-reads", type=int, default=100000, help='Number of reads per file to compare. 0 to disable and compare the whole file')
    parser.add_argument("-d", "--one_direction", default=False, action="store_true",help="Compare R1-files only")
    parser.add_argument("-s", "--save_reads", default=False, action="store_true", help="Save a file with reads of different length")
    parser.add_argument("-f", "--finalize_only", default=False, action="store_true", help="Output results from a previous analysis only")

    args = parser.parse_args()

    if args.bcl2fastq_dir and args.convert_dir and not args.finalize_only:
        print('Finding samples and files...\n')
        samples = setup_files_and_samples(args.bcl2fastq_dir, args.convert_dir)
        print(f"Found {len(samples)} samples\n")

        print(f"Preparing samples...\n")
        samples_dict = process_samples(samples, args.one_direction)

        print(f"Making output directories in {args.run_dir}\n")
        (args.run_dir / "results").mkdir(parents=True, exist_ok=True)
        (args.run_dir / "logs").mkdir(parents=True, exist_ok=True)

        print(f"Processing samples...")
        print("======================")
        run_snakemake(samples_dict, args.run_dir, args.n_reads)
        print("Done!\n")
    
    print("Finalizing results\n")
    samples = finalize_results(args.run_dir)

    if args.save_reads:
        print("Saving reads of different length to file\n")
        save_diff_reads(samples, args.run_dir)

    print_results(samples)
