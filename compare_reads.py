import argparse
from collections import Counter
import gzip
import json
from pathlib import Path


class QualityAnalyzer:
    def __init__(self, max_reads_per_tile=1000):
        self.max_reads_per_tile = max_reads_per_tile
        self.stats = {}

    def add_read(self, header, quality):
        fields = header.split()[0].lstrip("@").split(":")

        lane = int(fields[3])
        tile = int(fields[4])

        key = f"{lane}:{tile}"

        if key not in self.stats:
            self.stats[key] = {
                "count": 0,
                "quality_sum": 0.0,
            }

        stats = self.stats[key]

        if stats["count"] >= self.max_reads_per_tile:
            return

        mean_quality = sum(ord(q) - 33 for q in quality) / len(quality)

        stats["count"] += 1
        stats["quality_sum"] += mean_quality

    def results(self):
        return {
            key: {
                "count": stats["count"],
                "mean_quality": stats["quality_sum"] / stats["count"],
            }
            for key, stats in self.stats.items()
        }


def fastq_reader(fastq_file, n_reads):
    with gzip.open(fastq_file, "rt") as f:
        i = 0

        while n_reads == 0 or i < n_reads:
            header = f.readline().rstrip()

            if not header:
                break

            sequence = f.readline().rstrip()
            f.readline()
            quality = f.readline().rstrip()

            yield header.split()[0], sequence, quality

            i += 1


def compare(sample, convert_file, bcl2fastq_file, n_reads):
    
    quality = QualityAnalyzer()
    length_counts = {
            "convert": Counter(),
            "bcl2fastq": Counter(),
        }

    results = {
    "read_count": 0,
    "base_match_count": 0,
    "qual_match_count": 0,
    "length_diff_count": 0,
    "length_diff_reads": {},
    }

    for convert, bcl2fastq in zip(
        fastq_reader(convert_file, n_reads),
        fastq_reader(bcl2fastq_file, n_reads),
    ):
        convert_name, convert_seq, convert_qual = convert
        bcl_name, bcl_seq, bcl_qual = bcl2fastq

        if convert_name != bcl_name:
            raise ValueError(
                f"Read order differs: {convert_name} != {bcl_name}"
            )

        length_counts["convert"][len(convert_seq)] += 1
        length_counts["bcl2fastq"][len(bcl_seq)] += 1

        quality.add_read(bcl_name, bcl_qual)
        results["read_count"] += 1

        if len(convert_seq) != len(bcl_seq):
            results["length_diff_reads"][bcl_name] = {
                "convert": convert_seq,
                "convert_qual": convert_qual,
                "bcl2fastq": bcl_seq,
                "bcl2fastq_qual": bcl_qual,
            }
            results["length_diff_count"] += 1
            continue
        base_match = 0
        qual_match = 0
        string_length = 0

        for cb, cq, bb, bq in zip(
                convert_seq,
                convert_qual,
                bcl_seq,
                bcl_qual,
                ):
            base_match += cb == bb
            qual_match += cq == bq
            string_length += 1

        # For now, everything matches, but if not, add functionality to see how much it differs
        #base_ratio = base_match / string_length
        #qual_ratio = qual_match / string_length

        results["base_match_count"] += base_match == string_length
        results["qual_match_count"] += qual_match == string_length
 
        if results["read_count"]  % 100000000 == 0:
            print(f"Parsed {results['read_count']} reads from {sample}")

    results["length_counts"] = {
        source: dict(counts)
        for source, counts in length_counts.items()
    }

    results["quality"] = quality.results()
    return results


def main(sample, bcl2fastq_file, convert_file, n_reads, run_dir):
    results = compare(sample, convert_file, bcl2fastq_file, n_reads)

    with open(f"{run_dir}/results/{sample}.json", "w") as f:
        json.dump(results, f, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    
    parser.add_argument("-s", "--sample", help='Sample name')
    parser.add_argument("-b", "--bcl2fastq-file", type=Path, required=True)
    parser.add_argument("-c", "--convert-file", type=Path, required=True)
    parser.add_argument("-n", "--n-reads", type=int, default=10000, help='Number of reads per file to compare. 0 to disable if the whole file')
    parser.add_argument("-o", "--run-dir", type=Path, required=True, help='help="Output directory')

    args = parser.parse_args()

    main(
            args.sample,
            args.bcl2fastq_file,
            args.convert_file,
            args.n_reads,
            args.run_dir,
            )
