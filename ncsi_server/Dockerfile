ARG BUILD_FROM
FROM $BUILD_FROM

RUN apk add --no-cache python3

COPY rootfs /

RUN chmod a+x /usr/bin/ncsi_server.py

CMD [ "python3", "/usr/bin/ncsi_server.py" ]
