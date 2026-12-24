ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN addgroup -S -g 10001 s0 && adduser -S -D -H -u 10001 -G s0 -h /var/lib/s0 -s /bin/false s0 \
 && install -d -o s0 -g s0 -m 700 /data /data1 /data2 /var/lib/s0
COPY ca-certificates.crt /etc/ssl/certs/
COPY s0 caddy /usr/local/bin/
COPY Caddyfile /etc/s0/Caddyfile
COPY entrypoint.sh /usr/local/bin/s0-entrypoint
COPY licenses /usr/share/doc/s0/
ENV S0_BIND=0.0.0.0 XDG_DATA_HOME=/var/lib/s0 XDG_CONFIG_HOME=/var/lib/s0
USER 10001:10001
VOLUME ["/data", "/var/lib/s0"]
EXPOSE 9443
HEALTHCHECK --interval=10s --timeout=6s --start-period=60s --start-interval=2s CMD ["s0-entrypoint", "check"]
ENTRYPOINT ["s0-entrypoint"]
CMD ["server", "--data", "/data"]
