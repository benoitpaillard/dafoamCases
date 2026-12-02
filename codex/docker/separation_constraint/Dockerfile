ARG DAFOAM_BASE_IMAGE=dafoam/opt-packages:v5.1.0-geograd
FROM ${DAFOAM_BASE_IMAGE}

ARG DAFOAM_BUILD_JOBS=16
ENV DAFOAM_BUILD_JOBS=${DAFOAM_BUILD_JOBS}

USER root
COPY DAFunctionWallShearStressSoftplus.H /tmp/separation_constraint/
COPY DAFunctionWallShearStressSoftplus.C /tmp/separation_constraint/
COPY install_wall_shear_constraint.sh /tmp/separation_constraint/
RUN chmod +x /tmp/separation_constraint/install_wall_shear_constraint.sh \
    && /tmp/separation_constraint/install_wall_shear_constraint.sh \
    && rm -rf /tmp/separation_constraint

LABEL org.opencontainers.image.title="DAFoam v5.1.0 with GeoGrad and smooth separated-area constraint"
LABEL org.opencontainers.image.description="Adds adjoint-differentiable reverse-intensity and separated-area wall-shear measures"
