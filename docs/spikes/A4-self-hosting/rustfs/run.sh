# run.sh node version ; volumes and optional extra env in rustfs/volumes and rustfs/extra.env
docker run -d --name rustfs$1 --hostname rustfs$1 --network a4 --ip 10.77.0.2$1 --restart unless-stopped --env-file rustfs/common.env -e RUSTFS_VOLUMES="$(cat rustfs/volumes)" -v /srv/a4/m/rustfs$1:/data:rslave rustfs/rustfs:$2 >/dev/null
