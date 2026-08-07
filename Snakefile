import json
from pathlib import Path

RUN_DIR = Path(config["run_dir"])

with open(RUN_DIR / "samples.json") as f:
    samples = json.load(f)


rule all:
    input:
        expand(
            str(RUN_DIR / "results" / "{sample}.json"),
            sample=samples.keys(),
        )

rule compare:
    params:
        n_reads = config["n_reads"]
    input:
        convert=lambda wc: samples[wc.sample]["convert"],
        bcl2fastq=lambda wc: samples[wc.sample]["bcl2fastq"]
    output:
        str(RUN_DIR / "results" / "{sample}.json")
    shell:
        """
        python -u compare_reads.py \
            -s {wildcards.sample} \
            -b {input.bcl2fastq} \
            -c {input.convert} \
            -n {params.n_reads} \
            -o {RUN_DIR}
        """
