FROM postgres:18.4-alpine

RUN apk add --no-cache bash postgresql18-client restic minio-client ca-certificates curl jq
RUN ln -s /usr/bin/mcli /usr/local/bin/mc
RUN addgroup -S fbm && adduser -S -G fbm fbm
WORKDIR /opt/fbm
COPY --chown=fbm:fbm infra/backup/*.sh /opt/fbm/
USER fbm
CMD ["restic", "version"]
