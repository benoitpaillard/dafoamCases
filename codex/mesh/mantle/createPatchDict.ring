FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object createPatchDict;
}
// Mantle backend: after stitchMesh, merge the Mantle symmetry planes with the
// ring front/back into sym and the four ring sides into inout. The emptied
// mantleOuter/ringInner patches are removed by createPatch.
pointSync false;
patches
(
    { name sym; patchInfo { type symmetry; } constructFrom patches; patches (sym front back); }
    { name inout; patchInfo { type patch; } constructFrom patches; patches (inlet outlet bottom top); }
);
