/*---------------------------------------------------------------------------*\

    DAFoam  : Discrete Adjoint with OpenFOAM
    Version : v5

    Description:
        Smooth area-averaged reverse-wall-shear functional

\*---------------------------------------------------------------------------*/

#ifndef DAFunctionWallShearStressSoftplus_H
#define DAFunctionWallShearStressSoftplus_H

#include "DAFunction.H"
#include "DAGlobalVar.H"
#include "addToRunTimeSelectionTable.H"

namespace Foam
{

class DAFunctionWallShearStressSoftplus
    : public DAFunction
{
protected:
    /// Direction used to distinguish downstream from reverse wall shear.
    vector flowDir_;

    /// Unit lift direction used by the smooth suction-side weighting.
    vector liftDir_;

    /// fixedDirection or parallelToFlow.
    word dirMode_;

    /// Coordinate indices used by the patchVelocity angle input.
    label flowAxisIndex_;
    label normalAxisIndex_;

    /// Wall-stress transition scale [Pa].
    scalar tauRef_;

    /// Sharpness of the smooth reverse-shear response.
    scalar coeffSoftplus_;

    /// reverseIntensity (legacy) or separatedAreaFraction.
    word measureMode_;

    /// all or suction; suction uses a smooth face-normal weight.
    word surfaceMode_;

    /// Sharpness of the suction-side face-normal weighting.
    scalar sideSharpness_;

    /// Turbulence model used to obtain the effective viscous stress.
    const DATurbulenceModel& daTurb_;

    /// Update flow and lift directions when AOA is a design variable.
    void updateDirections();

public:
    TypeName("wallShearStressSoftplus");

    DAFunctionWallShearStressSoftplus(
        const fvMesh& mesh,
        const DAOption& daOption,
        const DAModel& daModel,
        const DAIndex& daIndex,
        const word functionName);

    virtual ~DAFunctionWallShearStressSoftplus()
    {
    }

    virtual scalar calcFunction();
};

} // End namespace Foam

#endif

// ************************************************************************* //
