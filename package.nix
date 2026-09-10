{
  atkinson-hyperlegible,
  grub2,
  imagemagick,
  lib,
  makeWrapper,
  python3,
  refind,
  stdenvNoCC,
  distroName ? "ZenOS",
  releaseVersion ? "1.0.0Nb",
  deviceName ? "ZenOS",
  icon ? "negzero",
  color ? "C532FF",
}:

assert builtins.match "[0-9A-Fa-f]{6}" color != null;
assert builtins.match "[a-zA-Z0-9_-]+" icon != null;

stdenvNoCC.mkDerivation {
  pname = "zenos-plymouth";
  version = "1.0.0Nb";
  src = lib.cleanSource ./.;
  outputs = [
    "out"
    "boot"
  ];
  nativeBuildInputs = [
    imagemagick
    grub2
    makeWrapper
  ];
  dontConfigure = true;

  inherit
    distroName
    releaseVersion
    deviceName
    icon
    color
    ;
  fontRegular = "${atkinson-hyperlegible}/share/fonts/opentype/AtkinsonHyperlegible-Regular.otf";
  fontBold = "${atkinson-hyperlegible}/share/fonts/opentype/AtkinsonHyperlegible-Bold.otf";

  buildPhase = ''
    runHook preBuild
    bash scripts/render.sh
    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall
    theme="$out/share/plymouth/themes/zenos"
    install -d "$theme" "$boot/share/zenos/boot" "$boot/bin"
    cp build/plymouth/* "$theme/"
    substituteInPlace "$theme/zenos.plymouth" --replace-fail @THEME@ "$theme"
    cp -r build/grub assets/refind "$boot/share/zenos/boot/"
    install -m 0644 scripts/install-refind.py "$boot/share/zenos/boot/install-refind.py"
    makeWrapper ${python3}/bin/python3 "$boot/bin/zenos-install-refind" \
      --add-flags "$boot/share/zenos/boot/install-refind.py" \
      --add-flags "--resources $boot/share/zenos/boot/refind" \
      --add-flags "--refind-binary ${refind}/share/refind/refind_x64.efi"
    runHook postInstall
  '';

  passthru = { inherit releaseVersion; };
  meta = {
    description = "ZenOS baseline Plymouth animation and boot picker resources";
    license = lib.licenses.unfree;
    platforms = [ "x86_64-linux" ];
  };
}
