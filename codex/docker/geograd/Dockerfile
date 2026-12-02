ARG DAFOAM_BASE_IMAGE=dafoam/opt-packages:v5.1.0
FROM ${DAFOAM_BASE_IMAGE}

USER root
COPY install_geograd.sh /tmp/install_geograd.sh
RUN chmod 755 /tmp/install_geograd.sh

USER dafoamuser
ARG GEOGRAD_COMMIT=aad2cf59b469efc7079eb973b1ee1c86febba511
ENV GEOGRAD_COMMIT=${GEOGRAD_COMMIT}
RUN /tmp/install_geograd.sh

USER root
LABEL org.opencontainers.image.title="DAFoam v5.1.0 with pinned GeoGrad"
