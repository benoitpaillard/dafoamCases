/*---------------------------------------------------------------------------*\

    DAFoam  : Discrete Adjoint with OpenFOAM
    Version : v5

\*---------------------------------------------------------------------------*/

#include "DAFunctionWallShearStressSoftplus.H"

namespace Foam
{

defineTypeNameAndDebug(DAFunctionWallShearStressSoftplus, 0);
addToRunTimeSelectionTable(
    DAFunction,
    DAFunctionWallShearStressSoftplus,
    dictionary);

DAFunctionWallShearStressSoftplus::DAFunctionWallShearStressSoftplus(
    const fvMesh& mesh,
    const DAOption& daOption,
    const DAModel& daModel,
    const DAIndex& daIndex,
    const word functionName)
    : DAFunction(mesh, daOption, daModel, daIndex, functionName),
      daTurb_(daModel.getDATurbulenceModel())
{
    dirMode_ = functionDict_.lookupOrDefault<word>("directionMode", "parallelToFlow");
    flowDir_ = {1.0, 0.0, 0.0};
    liftDir_ = {0.0, 1.0, 0.0};
    spanDir_ = {0.0, 0.0, 1.0};
    flowAxisIndex_ = 0;
    normalAxisIndex_ = 1;

    if (dirMode_ == "fixedDirection")
    {
        scalarList direction;
        functionDict_.readEntry<scalarList>("direction", direction);
        if (direction.size() != 3)
        {
            FatalErrorInFunction
                << "direction must contain three components" << abort(FatalError);
        }
        flowDir_ = {direction[0], direction[1], direction[2]};
        flowDir_ /= mag(flowDir_);
        liftDir_ = {-flowDir_[1], flowDir_[0], 0.0};
    }
    else if (dirMode_ == "parallelToFlow" || dirMode_ == "geometricTangent")
    {
        const word patchVelocityInputName =
            functionDict_.getWord("patchVelocityInputName");
        const dictionary& patchVSubDict =
            daOption_.getAllOptions().subDict("inputInfo").subDict(patchVelocityInputName);
        HashTable<label> axisIndices;
        axisIndices.set("x", 0);
        axisIndices.set("y", 1);
        axisIndices.set("z", 2);
        flowAxisIndex_ = axisIndices[patchVSubDict.getWord("flowAxis")];
        normalAxisIndex_ = axisIndices[patchVSubDict.getWord("normalAxis")];
        if (flowAxisIndex_ == normalAxisIndex_)
        {
            FatalErrorInFunction
                << "flowAxis and normalAxis must differ" << abort(FatalError);
        }
        vector flowAxis = vector::zero;
        vector normalAxis = vector::zero;
        flowAxis[flowAxisIndex_] = 1.0;
        normalAxis[normalAxisIndex_] = 1.0;
        spanDir_ = flowAxis ^ normalAxis;
    }
    else
    {
        FatalErrorInFunction
            << "directionMode " << dirMode_ << " is not supported. "
            << "Options are fixedDirection, parallelToFlow or geometricTangent."
            << abort(FatalError);
    }

    tauRef_ = functionDict_.lookupOrDefault<scalar>("tauRef", 1.0);
    coeffSoftplus_ = functionDict_.lookupOrDefault<scalar>("coeffSoftplus", 10.0);
    measureMode_ = functionDict_.lookupOrDefault<word>(
        "measureMode", "separatedAreaFraction");
    surfaceMode_ = functionDict_.lookupOrDefault<word>("surfaceMode", "all");
    sideSharpness_ = functionDict_.lookupOrDefault<scalar>("sideSharpness", 20.0);

    if (tauRef_ <= 0.0 || coeffSoftplus_ <= 0.0 || sideSharpness_ <= 0.0)
    {
        FatalErrorInFunction
            << "tauRef, coeffSoftplus, and sideSharpness must be positive"
            << abort(FatalError);
    }
    if (surfaceMode_ != "all" && surfaceMode_ != "suction")
    {
        FatalErrorInFunction
            << "surfaceMode " << surfaceMode_ << " is not supported. "
            << "Options are all or suction." << abort(FatalError);
    }
    if (
        measureMode_ != "reverseIntensity"
        && measureMode_ != "separatedAreaFraction"
        && measureMode_ != "cfMargin")
    {
        FatalErrorInFunction
            << "measureMode " << measureMode_ << " is not supported. "
            << "Options are reverseIntensity, separatedAreaFraction or cfMargin."
            << abort(FatalError);
    }

    cfThreshold_ = 0.0;
    cfWidth_ = 1.0;
    cfReferencePressure_ = 1.0;
    if (measureMode_ == "cfMargin")
    {
        // No defaults: threshold, width and normalisation are part of the
        // definition. The negated comparisons also reject NaN.
        functionDict_.readEntry<scalar>("CfThreshold", cfThreshold_);
        functionDict_.readEntry<scalar>("CfWidth", cfWidth_);
        functionDict_.readEntry<scalar>("CfReferencePressure", cfReferencePressure_);
        if (
            !(cfThreshold_ >= 0.0) || !(cfThreshold_ < GREAT)
            || !(cfWidth_ > 0.0) || !(cfWidth_ < GREAT)
            || !(cfReferencePressure_ > 0.0) || !(cfReferencePressure_ < GREAT))
        {
            FatalErrorInFunction
                << "cfMargin requires finite CfThreshold >= 0, CfWidth > 0 "
                << "and CfReferencePressure > 0" << abort(FatalError);
        }
    }

    chordwiseMask_ = functionDict_.lookupOrDefault<word>("chordwiseMask", "none");
    chordWindowStart_ = 0.0;
    chordWindowEnd_ = 0.0;
    chordWindowWidth_ = 1.0;
    chordWindowHasEnd_ = 0;
    if (chordwiseMask_ == "smoothWindow")
    {
        functionDict_.readEntry<scalar>("chordWindowStart", chordWindowStart_);
        functionDict_.readEntry<scalar>("chordWindowWidth", chordWindowWidth_);
        if (functionDict_.found("chordWindowEnd"))
        {
            functionDict_.readEntry<scalar>("chordWindowEnd", chordWindowEnd_);
            chordWindowHasEnd_ = 1;
        }
        if (
            !(mag(chordWindowStart_) < GREAT) || !(mag(chordWindowEnd_) < GREAT)
            || !(chordWindowWidth_ > 0.0) || !(chordWindowWidth_ < GREAT))
        {
            FatalErrorInFunction
                << "smoothWindow requires finite chordWindowStart/End and "
                << "chordWindowWidth > 0" << abort(FatalError);
        }
    }
    else if (chordwiseMask_ != "none")
    {
        FatalErrorInFunction
            << "chordwiseMask " << chordwiseMask_ << " is not supported. "
            << "Options are none or smoothWindow." << abort(FatalError);
    }
}

void DAFunctionWallShearStressSoftplus::updateDirections()
{
    if (dirMode_ != "parallelToFlow" && dirMode_ != "geometricTangent")
    {
        return;
    }

    DAGlobalVar& globalVar = const_cast<DAGlobalVar&>(
        mesh_.thisDb().lookupObject<DAGlobalVar>("DAGlobalVar"));
    const scalar aoaRad = globalVar.patchVelocity[1]
        * constant::mathematical::pi / 180.0;
    const scalar compA = cos(aoaRad);
    const scalar compB = sin(aoaRad);

    flowDir_ = vector::zero;
    liftDir_ = vector::zero;
    flowDir_[flowAxisIndex_] = compA;
    flowDir_[normalAxisIndex_] = compB;
    liftDir_[flowAxisIndex_] = -compB;
    liftDir_[normalAxisIndex_] = compA;
}

scalar DAFunctionWallShearStressSoftplus::logistic(const scalar& argument)
{
    scalar value;
    if (argument > 0.0)
    {
        value = 1.0 / (1.0 + exp(-argument));
    }
    else
    {
        const scalar expArgument = exp(argument);
        value = expArgument / (1.0 + expArgument);
    }
    return value;
}

void DAFunctionWallShearStressSoftplus::calcChordFrame(
    scalar& centroidA,
    scalar& centroidB,
    scalar& axisA,
    scalar& axisB,
    scalar& sigma) const
{
    /*
    Element frame from area moments of the selected faces, evaluated on the
    current (deformed) mesh so that it stays in the AD chain. The centroid
    and the principal axis follow rigid motion of the element; no running
    min/max of face centres is used. A and B are the flow and normal axes.
    */
    const surfaceVectorField::Boundary& CfB = mesh_.Cf().boundaryField();
    const surfaceScalarField::Boundary& magSfB = mesh_.magSf().boundaryField();

    scalar totalArea = 0.0;
    scalar sumA = 0.0;
    scalar sumB = 0.0;
    forAll(faceSources_, idxI)
    {
        const label bFaceI = faceSources_[idxI] - daIndex_.nLocalInternalFaces;
        const label patchI = daIndex_.bFacePatchI[bFaceI];
        const label faceI = daIndex_.bFaceFaceI[bFaceI];
        const scalar area = magSfB[patchI][faceI];
        totalArea += area;
        sumA += area * CfB[patchI][faceI][flowAxisIndex_];
        sumB += area * CfB[patchI][faceI][normalAxisIndex_];
    }
    reduce(totalArea, sumOp<scalar>());
    reduce(sumA, sumOp<scalar>());
    reduce(sumB, sumOp<scalar>());
    if (totalArea <= SMALL)
    {
        FatalErrorInFunction
            << "Selected wall area is zero for function " << functionName_
            << abort(FatalError);
    }
    centroidA = sumA / totalArea;
    centroidB = sumB / totalArea;

    scalar momentAA = 0.0;
    scalar momentBB = 0.0;
    scalar momentAB = 0.0;
    forAll(faceSources_, idxI)
    {
        const label bFaceI = faceSources_[idxI] - daIndex_.nLocalInternalFaces;
        const label patchI = daIndex_.bFacePatchI[bFaceI];
        const label faceI = daIndex_.bFaceFaceI[bFaceI];
        const scalar area = magSfB[patchI][faceI];
        const scalar dA = CfB[patchI][faceI][flowAxisIndex_] - centroidA;
        const scalar dB = CfB[patchI][faceI][normalAxisIndex_] - centroidB;
        momentAA += area * dA * dA;
        momentBB += area * dB * dB;
        momentAB += area * dA * dB;
    }
    reduce(momentAA, sumOp<scalar>());
    reduce(momentBB, sumOp<scalar>());
    reduce(momentAB, sumOp<scalar>());
    momentAA /= totalArea;
    momentBB /= totalArea;
    momentAB /= totalArea;

    // Largest eigenvalue and its eigenvector of the 2x2 moment tensor. The
    // eigenvector form (lambda - BB, AB) has a non-negative flow-axis
    // component, which fixes the leading-to-trailing-edge orientation.
    const scalar halfDifference = 0.5 * (momentAA - momentBB);
    const scalar major = 0.5 * (momentAA + momentBB)
        + sqrt(halfDifference * halfDifference + momentAB * momentAB);
    const scalar minor = momentAA + momentBB - major;
    const scalar rawA = major - momentBB;
    const scalar rawB = momentAB;
    const scalar rawNorm = sqrt(rawA * rawA + rawB * rawB);
    if (major <= SMALL || rawNorm <= SMALL || minor > 0.25 * major)
    {
        FatalErrorInFunction
            << "Selected faces of " << functionName_
            << " are not elongated enough to define a chord axis"
            << abort(FatalError);
    }
    axisA = rawA / rawNorm;
    axisB = rawB / rawNorm;
    if (axisA < 0.1)
    {
        FatalErrorInFunction
            << "Chord axis of " << functionName_
            << " is nearly perpendicular to the reference flow axis"
            << abort(FatalError);
    }
    sigma = sqrt(major);
}

scalar DAFunctionWallShearStressSoftplus::calcFunction()
{
    /*
    The body-side viscous traction is consistent with DAFunctionForce:

        tauBody = (Sf / |Sf|) & devRhoReff

    Its component parallel to the freestream is positive for attached flow.
    Differentiable measures: reverseIntensity retains the original
    softplus(-tauParallel/tauRef). separatedAreaFraction uses a logistic
    approximation to the indicator tauParallel < 0, so its area-weighted
    result has the physically useful range [0, 1]. cfMargin uses the same
    logistic with a positive skin-friction threshold; it is a smoothed
    low-friction area fraction, not a separated fraction. For
    surfaceMode=suction, another smooth logistic function of the
    solid-to-fluid normal retains suction-side faces without introducing a
    discrete face-selection change during shape optimization.
    */
    this->updateDirections();

    tmp<volSymmTensorField> tdevRhoReff = daTurb_.devRhoReff();
    const volSymmTensorField::Boundary& devRhoReffB =
        tdevRhoReff().boundaryField();
    const surfaceVectorField::Boundary& SfB = mesh_.Sf().boundaryField();
    const surfaceScalarField::Boundary& magSfB = mesh_.magSf().boundaryField();
    const surfaceVectorField::Boundary& CfB = mesh_.Cf().boundaryField();

    const bool useTangent = (dirMode_ == "geometricTangent");
    const bool useCfMargin = (measureMode_ == "cfMargin");
    const bool useIntensity = (measureMode_ == "reverseIntensity");
    const bool useSuction = (surfaceMode_ == "suction");
    const bool useWindow = (chordwiseMask_ == "smoothWindow");

    scalar centroidA = 0.0;
    scalar centroidB = 0.0;
    scalar axisA = 1.0;
    scalar axisB = 0.0;
    scalar sigma = 1.0;
    if (useWindow)
    {
        this->calcChordFrame(centroidA, centroidB, axisA, axisB, sigma);
    }
    const scalar chordScale = sqrt(scalar(12.0)) * sigma;

    scalar weightedResponse = 0.0;
    scalar weightedArea = 0.0;

    forAll(faceSources_, idxI)
    {
        const label& functionFaceI = faceSources_[idxI];
        const label bFaceI = functionFaceI - daIndex_.nLocalInternalFaces;
        const label patchI = daIndex_.bFacePatchI[bFaceI];
        const label faceI = daIndex_.bFaceFaceI[bFaceI];
        const scalar area = magSfB[patchI][faceI];
        const vector fluidOutwardNormal = SfB[patchI][faceI] / area;
        const vector tauBody = fluidOutwardNormal & devRhoReffB[patchI][faceI];

        scalar tauProjected;
        if (useTangent)
        {
            // Tangent from the leading to the trailing edge on the suction
            // side, continuous around the closed contour and independent of
            // the instantaneous shear sign. Only defined on 2-D extrusions.
            const vector solidToFluidNormal = -fluidOutwardNormal;
            if (mag(solidToFluidNormal & spanDir_) > 1.0e-6)
            {
                FatalErrorInFunction
                    << "geometricTangent requires a spanwise-extruded wall; "
                    << "function " << functionName_ << abort(FatalError);
            }
            const vector tangent = solidToFluidNormal ^ spanDir_;
            tauProjected = tauBody & tangent;
        }
        else
        {
            tauProjected = tauBody & flowDir_;
        }

        scalar response;
        if (useCfMargin)
        {
            const scalar cf = tauProjected / cfReferencePressure_;
            const scalar marginArgument = (cfThreshold_ - cf) / cfWidth_;
            response = logistic(marginArgument);
        }
        else
        {
            const scalar reverseArgument = -(tauProjected) / tauRef_;
            // Stable softplus: log(1 + exp(beta*x)) / beta. The area-fraction
            // alternative is the stable logistic sigmoid(beta*x).
            const scalar betaArgument = coeffSoftplus_ * reverseArgument;
            if (useIntensity)
            {
                if (betaArgument > 0.0)
                {
                    response = reverseArgument
                        + log(1.0 + exp(-betaArgument)) / coeffSoftplus_;
                }
                else
                {
                    response = log(1.0 + exp(betaArgument)) / coeffSoftplus_;
                }
            }
            else
            {
                response = logistic(betaArgument);
            }
        }

        scalar sideWeight = 1.0;
        if (useSuction)
        {
            const vector solidToFluidNormal = -fluidOutwardNormal;
            const scalar sideArgument =
                sideSharpness_ * (solidToFluidNormal & liftDir_);
            sideWeight = logistic(sideArgument);
        }

        scalar windowWeight = 1.0;
        if (useWindow)
        {
            const scalar chordCoordinate = 0.5
                + ((CfB[patchI][faceI][flowAxisIndex_] - centroidA) * axisA
                    + (CfB[patchI][faceI][normalAxisIndex_] - centroidB) * axisB)
                    / chordScale;
            const scalar startArgument =
                (chordCoordinate - chordWindowStart_) / chordWindowWidth_;
            windowWeight = logistic(startArgument);
            if (chordWindowHasEnd_)
            {
                const scalar endArgument =
                    (chordWindowEnd_ - chordCoordinate) / chordWindowWidth_;
                windowWeight *= logistic(endArgument);
            }
        }

        weightedResponse += sideWeight * windowWeight * area * response;
        weightedArea += sideWeight * windowWeight * area;
    }

    reduce(weightedResponse, sumOp<scalar>());
    reduce(weightedArea, sumOp<scalar>());
    if (weightedArea <= SMALL)
    {
        FatalErrorInFunction
            << "Selected wall area is zero for function " << functionName_
            << abort(FatalError);
    }

    scalar functionValue = scale_ * weightedResponse / weightedArea;
    this->calcRefVar(functionValue);
    return functionValue;
}

} // End namespace Foam

// ************************************************************************* //
