# A fresh Ubuntu with only the README's WSL apt prerequisites and a pinned mise.
# tests/run-mise-linux.sh passes the package list and installs every pinned
# tool from config/mise/config.toml under the environment zshenv exports.
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd

ARG TARGETARCH
ARG APT_PACKAGES
ARG MISE_VERSION=2026.12.6

RUN test -n "$APT_PACKAGES" \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends \
        ca-certificates \
        locales \
        $APT_PACKAGES \
    && rm -rf /var/lib/apt/lists/* \
    && locale-gen en_US.UTF-8

RUN set -eux; \
    case "$TARGETARCH" in \
        amd64) \
            mise_arch=x64; \
            mise_sha256=073b574ef96a105ce36b0a7cfd714f5f2030b4da6639a5189e08cf95d32377a8 \
            ;; \
        arm64) \
            mise_arch=arm64; \
            mise_sha256=b9feb492d97f0005cb26c6f3be4a7f217cd14937be6d3eae1214254e1cf2a8b6 \
            ;; \
        *) \
            echo "unsupported target architecture: $TARGETARCH" >&2; \
            exit 64 \
            ;; \
    esac; \
    mise_archive="mise-v${MISE_VERSION}-linux-${mise_arch}.tar.gz"; \
    curl --fail --location --silent --show-error \
        "https://github.com/jdx/mise/releases/download/v${MISE_VERSION}/${mise_archive}" \
        --output "/tmp/${mise_archive}"; \
    echo "${mise_sha256}  /tmp/${mise_archive}" | sha256sum --check --strict; \
    tar --extract --gzip --file "/tmp/${mise_archive}" --directory /tmp mise/bin/mise; \
    install --mode 0755 /tmp/mise/bin/mise /usr/local/bin/mise; \
    rm -rf "/tmp/${mise_archive}" /tmp/mise

RUN useradd --create-home --shell /usr/bin/zsh acceptance
USER acceptance
WORKDIR /home/acceptance
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8
