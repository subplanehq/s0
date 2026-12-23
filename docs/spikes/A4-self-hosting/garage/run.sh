# run.sh node version
docker run -d --name garage$1 --network a4 --ip 10.77.0.1$1 --restart unless-stopped -v $PWD/garage/g$1.toml:/etc/garage.toml:ro -v /srv/a4/m/garage$1:/var/lib/garage:rslave dxflrs/garage:$2 >/dev/null
