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
    else if (dirMode_ == "parallelToFlow")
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
    }
    else
    {
        FatalErrorInFunction
            << "directionMode " << dirMode_ << " is not supported. "
            << "Options are fixedDirection or parallelToFlow."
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
        && measureMode_ != "separatedAreaFraction")
    {
        FatalErrorInFunction
            << "measureMode " << measureMode_ << " is not supported. "
            << "Options are reverseIntensity or separatedAreaFraction."
            << abort(FatalError);
    }
}

void DAFunctionWallShearStressSoftplus::updateDirections()
{
    if (dirMode_ != "parallelToFlow")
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

scalar DAFunctionWallShearStressSoftplus::calcFunction()
{
    /*
    The body-side viscous traction is consistent with DAFunctionForce:

        tauBody = (Sf / |Sf|) & devRhoReff

    Its component parallel to the freestream is positive for attached flow.
    Two differentiable measures are available. reverseIntensity retains the
    original softplus(-tauParallel/tauRef). separatedAreaFraction uses a
    logistic approximation to the indicator tauParallel < 0, so its
    area-weighted result has the physically useful range [0, 1]. For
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
        const scalar reverseArgument = -(tauBody & flowDir_) / tauRef_;

        // Stable softplus: log(1 + exp(beta*x)) / beta. The area-fraction
        // alternative is the stable logistic sigmoid(beta*x).
        scalar response;
        const scalar betaArgument = coeffSoftplus_ * reverseArgument;
        if (measureMode_ == "reverseIntensity")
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
            if (betaArgument > 0.0)
            {
                response = 1.0 / (1.0 + exp(-betaArgument));
            }
            else
            {
                const scalar expArgument = exp(betaArgument);
                response = expArgument / (1.0 + expArgument);
            }
        }

        scalar sideWeight = 1.0;
        if (surfaceMode_ == "suction")
        {
            const vector solidToFluidNormal = -fluidOutwardNormal;
            const scalar sideArgument =
                sideSharpness_ * (solidToFluidNormal & liftDir_);
            if (sideArgument > 0.0)
            {
                sideWeight = 1.0 / (1.0 + exp(-sideArgument));
            }
            else
            {
                const scalar expArgument = exp(sideArgument);
                sideWeight = expArgument / (1.0 + expArgument);
            }
        }

        weightedResponse += sideWeight * area * response;
        weightedArea += sideWeight * area;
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
