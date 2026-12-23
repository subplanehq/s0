. ./lib.sh; T=$(now)
ls0(){ (cd $W/m/garage$1/data && find . -type f ! -name '*marker*' | sed 's#.*/##; s/\..*//' | sort | comm -12 - ./log/garage-preload.txt | wc -l); }
for i in $(seq 90); do echo "$(el $T)s n1=$(ls0 1) n2=$(ls0 2) n3=$(ls0 3) n4=$(ls0 4) q=$(docker exec garage1 /garage status 2>/dev/null | awk '/v2/{printf "%s ",$(NF-1)}')"; sleep 10; done
