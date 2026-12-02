ARG DAFOAM_BASE_IMAGE=dafoam/opt-packages:v5.1.0-geograd-stallguard
FROM ${DAFOAM_BASE_IMAGE}

USER root

# Gmsh supplies the deterministic CAD/mesh kernel used by the conformal
# structured-layer prototype. OpenFOAM's gmshToFoam converter is already
# provided by the DAFoam base image.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        gmsh \
    && rm -rf /var/lib/apt/lists/* \
    && gmsh -version

LABEL org.opencontainers.image.title="DAFoam v5.1 stallguard with Gmsh"
LABEL org.opencontainers.image.description="Adds Gmsh for deterministic conformal two-element structured-layer meshes"
