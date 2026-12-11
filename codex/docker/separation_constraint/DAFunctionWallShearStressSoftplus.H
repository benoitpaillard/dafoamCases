/*---------------------------------------------------------------------------*\

    DAFoam  : Discrete Adjoint with OpenFOAM
    Version : v5

    Description:
        Smooth area-averaged wall-shear functionals.

        measureMode
            reverseIntensity       softplus of reversed wall shear (legacy)
            separatedAreaFraction  smooth fraction with reversed shear (default)
            cfMargin               smooth fraction with skin friction below a
                                   positive threshold:
                                   sigmoid((CfThreshold - Cf)/CfWidth), with
                                   Cf = (tauBody & direction)/CfReferencePressure

        directionMode
            parallelToFlow         projection on the freestream (default)
            fixedDirection         projection on a given direction
            geometricTangent       projection on the wall tangent that runs
                                   from the leading to the trailing edge on
                                   the suction side (2-D extruded walls only)

        chordwiseMask
            none                   no chordwise weighting (default)
            smoothWindow           smooth window in the element chord
                                   coordinate built from area moments of the
                                   selected faces; it follows rigid motion of
                                   the element and stays in the AD chain

        Absent options reproduce the previous behaviour exactly.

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

    /// Unit spanwise direction (flow axis x normal axis) of a 2-D extrusion.
    vector spanDir_;

    /// fixedDirection, parallelToFlow or geometricTangent.
    word dirMode_;

    /// Coordinate indices used by the patchVelocity angle input.
    label flowAxisIndex_;
    label normalAxisIndex_;

    /// Wall-stress transition scale [Pa].
    scalar tauRef_;

    /// Sharpness of the smooth reverse-shear response.
    scalar coeffSoftplus_;

    /// reverseIntensity (legacy), separatedAreaFraction or cfMargin.
    word measureMode_;

    /// cfMargin: threshold, smoothing width and reference pressure (solver units).
    scalar cfThreshold_;
    scalar cfWidth_;
    scalar cfReferencePressure_;

    /// all or suction; suction uses a smooth face-normal weight.
    word surfaceMode_;

    /// Sharpness of the suction-side face-normal weighting.
    scalar sideSharpness_;

    /// none or smoothWindow, and the window in the chord coordinate.
    word chordwiseMask_;
    scalar chordWindowStart_;
    scalar chordWindowEnd_;
    scalar chordWindowWidth_;
    label chordWindowHasEnd_;

    /// Turbulence model used to obtain the effective viscous stress.
    const DATurbulenceModel& daTurb_;

    /// Update flow and lift directions when AOA is a design variable.
    void updateDirections();

    /// Area-moment frame of the selected faces: centroid, chord axis, scale.
    void calcChordFrame(
        scalar& centroidA,
        scalar& centroidB,
        scalar& axisA,
        scalar& axisB,
        scalar& sigma) const;

    /// Numerically stable logistic function.
    static scalar logistic(const scalar& argument);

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
