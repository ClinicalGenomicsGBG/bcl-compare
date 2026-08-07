#!/bin/bash -l

#$ -cwd
#$ -q development.q

module load micromamba
micromamba activate bcl-compare

bash "$1"
