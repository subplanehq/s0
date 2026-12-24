# A machine with systemd, for systemd.sh.
ARG BASE=ubuntu:24.04
FROM $BASE
RUN apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends systemd systemd-sysv e2fsprogs mount procps
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
