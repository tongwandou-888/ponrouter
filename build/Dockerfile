# PON_Router ISO 构建容器
# 用法（在项目根目录）：
#   docker build -f build/Dockerfile -t ponrouter-build .
#   docker run --rm -v "$PWD/build/out:/src/build/out" ponrouter-build
# 产物会出现在 build/out/
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates tar gzip xz-utils zstd make gawk \
    unzip rsync bc file python3 git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY . /src

RUN chmod +x /src/build/build-iso.sh
ENTRYPOINT ["/bin/bash", "/src/build/build-iso.sh"]
