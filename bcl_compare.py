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


def get_headers(samples, threshold=5):
    lengths = {
        length
        for sample in samples.values()
        for read in ("R1", "R2")
        for source in ("convert", "bcl2fastq")
        for length, percentage in sample.length_percentages(
            read, source
        ).items()
        if percentage > threshold
    }

    filtered_lengths = {
        length
        for sample in samples.values()
        for read in ("R1", "R2")
        for source in ("convert", "bcl2fastq")
        for length, percentage in sample.length_percentages(
            read, source
        ).items()
        if 0 < percentage <= threshold
    }

    lengths = sorted(lengths, reverse=True)

    overflow_header = (
        f"≤{max(filtered_lengths)}"
        if filtered_lengths
        else "Other"
    )

    headers = [
        "Sample", "Read", "Reads", "Len Δ", "Diff %",
        "Compared", "Seq match", "Seq %",
        "Qual match", "Qual %",
        *map(str, lengths),
        overflow_header,
    ]

    return headers, lengths


def get_rows(samples, lengths):
    rows = []

    for sample in samples.values():
        for read, stats in sample.stats.items():
            if stats["read_count"] == 0:
                continue

            compared = stats["read_count"] - stats["length_diff_count"]
            diff_fraction = sample.length_diff_fraction(read)

            convert = sample.length_percentages(read, "convert")
            bcl2fastq = sample.length_percentages(read, "bcl2fastq")

            length_values = []

            for length in lengths:
                c = convert.get(length, 0)
                b = bcl2fastq.get(length, 0)

                value = (
                    f"{c:.1f}%"
                    if round(c, 1) == round(b, 1)
                    else f"{c:.1f}%/{b:.1f}%"
                )
                length_values.append(value)

            convert_overflow = sum(
                percentage
                for length, percentage in convert.items()
                if length not in lengths
            )
            bcl2fastq_overflow = sum(
                percentage
                for length, percentage in bcl2fastq.items()
                if length not in lengths
            )

            overflow_value = (
                f"{convert_overflow:.1f}%"
                if abs(convert_overflow - bcl2fastq_overflow) < 0.005
                else f"{convert_overflow:.1f}%/{bcl2fastq_overflow:.1f}%"
            )

            rows.append([
                sample.name,
                read,
                stats["read_count"],
                stats["length_diff_count"],
                "-" if diff_fraction == 0 else f"{diff_fraction:.5%}",
                compared,
                stats["base_match_count"],
                f"{sample.base_match_fraction(read):.2%}",
                stats["qual_match_count"],
                f"{sample.qual_match_fraction(read):.2%}",
                *length_values,
                overflow_value,
            ])

    return rows


def prepare_results(samples):
    headers = get_headers(samples)
    rows = get_rows(samples, headers)
    return headers, rows


def print_markdown_table(headers, rows):
    print(" | ".join(headers))
    print(" | ".join("---" for _ in headers))

    for row in rows:
        print(" | ".join(str(value) for value in row))


def print_table(headers, rows):
    widths = [
        max(len(str(header)), *(len(str(row[i])) for row in rows))
        for i, header in enumerate(headers)
    ]

    def format_row(row):
        return "  ".join(
            f"{str(value):<{widths[i]}}"
            for i, value in enumerate(row)
        )

    header = format_row(headers)
    print(header)
    print("-" * len(header))

    for row in rows:
        print(format_row(row))


def print_results(samples, markdown=False):
    headers, lengths = get_headers(samples)
    rows = get_rows(samples, lengths)
    if markdown:
        print_markdown_table(headers, rows)
    else:
        print_table(headers, rows)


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

    parser = argparse.ArgumentParser(
        description=(
            "Compare FASTQ files generated by bcl2fastq and bcl-convert. "
            "Matches samples between the two output directories and compares "
            "read sequences, quality scores and read lengths. "
            "Results are summarized per sample and read direction. "
            "Supports comparing a subset of reads or entire FASTQ files, "
            "and optionally saving reads with differing lengths."
        )
    )

    parser.add_argument("-b", "--bcl2fastq-dir", type=Path, help='Directory with bcl2fastq fastq-files')
    parser.add_argument("-c", "--convert-dir", type=Path, help='Directory with bcl-convert fastq-files')
    parser.add_argument("-o", "--run-dir", type=Path, default=Path.cwd(), help='help="Output directory (default: current working directory)')
    parser.add_argument("-n", "--n-reads", type=int, default=100000, help='Number of reads per file to compare. 0 to disable and compare the whole file')
    parser.add_argument("-d", "--one_direction", default=False, action="store_true",help="Compare R1-files only")
    parser.add_argument("-s", "--save_reads", default=False, action="store_true", help="Save a file with reads of different length")
    parser.add_argument("-f", "--finalize_only", default=False, action="store_true", help="Output results from a previous analysis only")
    parser.add_argument("-m", "--markdown", default=False, action="store_true", help="Output the results table in markdown format")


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

    print_results(samples, args.markdown)
