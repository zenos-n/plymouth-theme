#!/usr/bin/env bash
set -euo pipefail

mkdir -p build/plymouth build/grub

# Renderer from zenos-next c24244cbf, with the current branding arguments.
magick -background none -density 1200 "icons/$icon.svg" \
  -resize 120x120 build/plymouth/icon_top.png
magick -background none -fill white -font "$fontBold" -pointsize 72 \
  label:"$deviceName" build/plymouth/host_text.png
magick -background none -fill white -font "$fontRegular" -pointsize 32 \
  label:"Powered by" build/plymouth/powered_by.png
magick -background none -density 1200 icons/zenos.svg \
  -resize 64x64 build/plymouth/icon_bottom.png
magick -background none -fill white -font "$fontRegular" -pointsize 48 \
  label:"$distroName " build/plymouth/os_name.png
magick -background none -fill white -font "$fontBold" -pointsize 48 \
  label:"$releaseVersion" build/plymouth/os_version.png
magick -background none -density 8000 icons/zenos.svg \
  -resize 1640x1640 -channel A -evaluate multiply 0.10 build/plymouth/watermark_bg.png
magick -size 600x600 xc:transparent -fill "#$color" \
  -draw 'rectangle 250,250 350,350' -blur 0x100 -resize 6000x6000 build/plymouth/glow.png
cp scripts/zenos.script assets/zenos.plymouth build/plymouth/

background=assets/refind/themes/zenos-picker/background.png
cp "$background" build/grub/background.png
magick "$background" -resize '800x600^' -gravity center -extent 800x600 \
  build/grub/background-bios.png
magick -background none -density 1200 icons/zenos.svg -resize 64x64 \
  -gravity east -splice 24x0 build/grub/header-icon.png
magick -background none -fill white -font "$fontRegular" -pointsize 48 \
  label:'ZenOS' -gravity east -splice 8x0 build/grub/header-name.png
magick -background none -fill white -font "$fontBold" -pointsize 48 \
  label:"$releaseVersion" build/grub/header-version.png
magick build/grub/header-icon.png build/grub/header-name.png build/grub/header-version.png \
  -gravity center +append -background none -gravity center -extent 900x120 \
  PNG32:build/grub/header.png
rm build/grub/header-icon.png build/grub/header-name.png build/grub/header-version.png
magick -size 880x56 xc:none -fill white \
  -draw 'roundrectangle 0,0 879,55 14,14' PNG32:build/grub/select_c.png
magick -size 880x28 xc:none -fill '#1b1b1b' \
  -draw 'roundrectangle 0,0 879,27 14,14' PNG32:build/grub/progress_track.png
magick -size 1x1 xc:none PNG32:build/grub/progress_clear_c.png
magick -size 28x28 xc:none -fill '#c532ff' \
  -draw 'circle 14,14 14,0' PNG32:build/grub/progress-fill-cap.png
magick build/grub/progress-fill-cap.png -crop 14x28+0+0 +repage \
  PNG32:build/grub/progress_fill_w.png
magick -size 2x28 xc:'#c532ff' PNG24:build/grub/progress_fill_c.png
magick -size 2x28 xc:'#c532ff' PNG24:build/grub/progress_fill_e.png
rm build/grub/progress-fill-cap.png
grub-mkfont --force-autohint --no-bitmap -s 28 -o build/grub/atkinson.pf2 "$fontRegular"
cp assets/grub-theme.txt build/grub/theme.txt
