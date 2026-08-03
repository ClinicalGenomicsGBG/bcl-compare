import argparse
from pathlib import Path
import gzip
from difflib import SequenceMatcher
import re
import time
import json

class Sample:
    def __init__(self, name):
        self.name = name
        self.bcl2fastq = {}
        self.convert = {}
        self.length_diff_reads = {}

        self.stats = {
            "R1": {
                "read_count": 0,
                "base_match_count": 0,
                "qual_match_count": 0,
                "length_diff_count": 0,
            },
            "R2": {
                "read_count": 0,
                "base_match_count": 0,
                "qual_match_count": 0,
                "length_diff_count": 0,
            },
        }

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

    def to_json(self):
        return self.length_diff_reads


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

def compare_reads(sample, convert_file, bcl2fastq_file, read_direction, n_reads):
    start = time.time()
    message_printed = False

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
        sample.stats[read_direction]["read_count"] += 1

        if len(convert_seq) != len(bcl_seq):
            sample.length_diff_reads[bcl_name] = {
                    "read_direction": read_direction,
                    "convert": convert_seq,
                    "convert_qual": convert_qual,
                    "bcl2fastq": bcl_seq,
                    "bcl2fastq_qual": bcl_qual,
                    }
            sample.stats[read_direction]["length_diff_count"] += 1
            continue

        base_match = 0
        qual_match = 0
        string_length = 0
        for x, convert_base in enumerate(convert_seq):
            convert_base_qual = convert_qual[x]
            bcl_base = bcl_seq[x]
            bcl_base_qual = bcl_qual[x]

            if convert_base == bcl_base:
                base_match += 1
            if convert_base_qual == bcl_base_qual:
                qual_match += 1

            string_length += 1
            
        base_ratio = base_match / string_length
        qual_ratio = qual_match / string_length

        sample.stats[read_direction]["base_match_count"] += 1 if base_ratio == 1.0 else 0
        sample.stats[read_direction]["qual_match_count"] += 1 if qual_ratio == 1.0 else 0
        
        if not message_printed and time.time() - start > 10:
            print(f"Comparing {read_direction}-reads from sample: {sample}")
            message_printed = True
        if sample.stats[read_direction]["read_count"]  % 10000000 == 0:
            print(f"Parsed {sample.stats[read_direction]["read_count"]} reads")
        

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


def process_samples(samples, n_reads, one_direction):
    reads = ('R1',) if args.one_direction else ('R1','R2')
    proc_start = time.perf_counter() 
    for sample in samples.values():
        for read in reads:
            sample_start = time.perf_counter()
            convert_file = sample.convert.get(read)
            bcl2fastq_file = sample.bcl2fastq.get(read)
            if convert_file and bcl2fastq_file:
                compare_reads(sample, convert_file, bcl2fastq_file, read, n_reads)
            elapsed = time.perf_counter() - sample_start
            if elapsed > 120:
                elapsed = elapsed / 60
                print(f"Time taken for {read}: {elapsed:.2f} minutes")
                print("-------------------------------")

    elapsed = round(time.perf_counter() - sample_start, 2)
    unit = "seconds"
    if elapsed > 120:
        elapsed / 60
        unit = "minutes"
    print (f'Done in {elapsed} {unit}')

def print_results(samples):
    print(
        f"{'Sample':<20} {'Read':<5} {'Reads':>10} "
        f"{'Length':>6} {'Diff %':>8} "
        f"{'Compared':>10} "
        f"{'Sequence':>12} {'Seq %':>8} "
        f"{'Quality':>12} {'Qual %':>8}"
    )
    print(
        f"{'':<20} {'':<5} {'':>10} "
        f"{'diff':>6} {'':>8} "
        f"{'':>10} "
        f"{'match':>12} {'':>8} "
        f"{'match':>12} {'':>8}"
    )
    print("-" * 110)

    for sample in samples.values():
        for read, stats in sample.stats.items():
            if stats["read_count"] == 0:
                continue

            compared = stats["read_count"] - stats["length_diff_count"]
            diff_fraction = sample.length_diff_fraction(read)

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
            )


def save_diff_reads(samples):
    data = {
            sample.name: sample.to_json()
            for sample in samples.values()
            if sample.length_diff_reads
            }
    with open("length_diff_reads.json", "w") as f:
        json.dump(data, f, indent=2)


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument("-b", "--bcl2fastq-dir", type=Path, required=True)
    parser.add_argument("-c", "--convert-dir", type=Path, required=True)
    parser.add_argument("-n", "--n-reads", type=int, default=10000, help='Number of reads per file to compare. 0 to disable if the whole file')
    parser.add_argument("-o", "--one_direction", default=False, action="store_true",help="Compare R1-files only")
    parser.add_argument("-s", "--save_reads", default=False, action="store_true", help="Save a file with reads of different length")

    args = parser.parse_args()

    print('Finding samples and files...')
    print()
    samples = setup_files_and_samples(args.bcl2fastq_dir, args.convert_dir)
    print(f"Found {len(samples)} samples")
    print()
    print(f"Processing samples...")
    print("======================")
    process_samples(samples, args.n_reads, args.one_direction)
    print()
    print()
    if args.save_reads:
        print("Saving reads of different length to file")
        save_diff_reads(samples)
    print()
    print_results(samples)
    
