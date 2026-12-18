#!/usr/bin/env bash
# Fair benchmark, 16-core PATH arm with level skipping, carried-over solve time and hours-focused rounds. Reuses the
# production runs in runs/bench. The model export runs next to production's 30 s start, so PATH's clock starts at
# max(start wall time, export time).
set -uo pipefail
cd ~/studies/mayo_staffing
IN=data/raw/ukg_poc_input_24w.json
B=runs/bench_v2
mkdir -p $B
EXPORT_S=${EXPORT_S:-94}
FLOORS=total_uncovered_shifts_priority_1=1,total_uncovered_shifts_priority_2=22,total_missing_shifts_priority_1=1,total_missing_shifts_priority_2=22,capacity_deviation=0

path() {
  local s=$1 start=runs/prod/t30-s$1
  local wall=$(python3 -c "import json;print(json.load(open('$start/result.json'))['wall_s'])")
  local offset=$(python3 -c "print(max($wall, $EXPORT_S))")
  local deadline=$(python3 -c "print(1800 - $offset)")
  local E=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(0,24,2)))")
  local O=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(1,23,2)))")
  local R0=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(0,24,3)))")
  local R1=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(1,24,3)))")
  local R2=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(2,24,3)))")
  echo "{\"start_wall_s\": $offset, \"export_s\": 0, \"deadline_s\": $deadline, \"export_parallel\": true}" > $B/path-s$s.clock.json
  CPUS=16 code/py.sh tools/hx_path.py --model runs/hx/full --input $IN --start $start/output.json --out $B/path-s$s \
    --rounds "$E;$O;$E;$O;focus0.3@$R0;focus0.3@$R1;focus0.3@$R2" --sweeps 6 --jobs 4 --workers 4 --seconds 30 \
    --seed $s --deadline $deadline --floors $FLOORS > $B/path-s$s.out 2>&1
}
export -f path
export IN B EXPORT_S FLOORS
for s in 0 1 2 3 4; do [ -e $B/prod1800-s$s ] || ln -s ../bench/prod1800-s$s $B/prod1800-s$s; done
printf '%s\n' 0 1 2 3 4 | xargs -P 3 -I{} bash -c 'path {}' > $B/path_lane.log 2>&1
echo done > $B/DONE
