@echo off
pushd \\wsl.localhost\Ubuntu-24.04\home\gavin\Operon\frontend
node node_modules\vite\bin\vite.js build %*
popd
