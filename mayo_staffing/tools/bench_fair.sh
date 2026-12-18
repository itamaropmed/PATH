#!/usr/bin/env bash
# Fair benchmark: production vs PATH, 16 cores per run, 30 minutes per run, seeds 0-4.
# Production: 1800 s, 16 threads, no early stop. PATH: starts from production's 30 s run of the same seed and gets
# 1800 s minus that run's wall time minus the model export time, on 16 cores (2 sub-solves x 8 threads).
set -uo pipefail
cd ~/studies/mayo_staffing
IN=data/raw/ukg_poc_input_24w.json
B=runs/bench
mkdir -p $B
EXPORT_S=${EXPORT_S:-94}

prod() {  # seed time out
  local s=$1 t=$2 out=$3
  [ -f $out/result.json ] && return 0
  for i in $(seq 1 120); do
    CPUS=16 code/py.sh tools/prod_run.py --input $IN --out $out --time $t --seed $s --threads 16 --no-improve-stop 0 \
      > $out.log 2>&1 && return 0
    grep -q "No token" $out.log || return 1
    sleep 30
  done
}

path() {  # seed
  local s=$1 start=runs/prod/t30-s$1
  local wall=$(python3 -c "import json;print(json.load(open('$start/result.json'))['wall_s'])")
  local deadline=$(python3 -c "print(1800 - $wall - $EXPORT_S)")
  local E=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(0,24,2)))")
  local O=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(1,23,2)))")
  local R0=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(0,24,3)))")
  local R1=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(1,24,3)))")
  local R2=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(2,24,3)))")
  echo "{\"start_wall_s\": $wall, \"export_s\": $EXPORT_S, \"deadline_s\": $deadline}" > $B/path-s$s.clock.json
  CPUS=16 code/py.sh tools/hx_path.py --model runs/hx/full --input $IN --start $start/output.json --out $B/path-s$s \
    --rounds "$E;$O;$E;$O;0.7@$R0;0.7@$R1;0.7@$R2" --sweeps 4 --jobs 2 --workers 8 --seconds 60 --seed $s \
    --deadline $deadline > $B/path-s$s.out 2>&1
}

export -f prod path
export IN B EXPORT_S

prod 3 30 runs/prod/t30-s3
prod 4 30 runs/prod/t30-s4
[ -d $B/prod1800-s0 ] || ln -s ../prod/t1800-s0-nostop $B/prod1800-s0

(printf '%s\n' 1 2 3 4 | xargs -P 2 -I{} bash -c 'prod {} 1800 runs/bench/prod1800-s{}') > $B/prod_lane.log 2>&1 &
(printf '%s\n' 0 1 2 3 4 | xargs -P 2 -I{} bash -c 'path {}') > $B/path_lane.log 2>&1 &
wait
echo done > $B/DONE
