FROM alpine:3.22

RUN apk add --no-cache bash postgresql18-client restic ca-certificates curl jq
RUN addgroup -S fbm && adduser -S -G fbm fbm
WORKDIR /opt/fbm
USER fbm
CMD ["restic", "version"]

