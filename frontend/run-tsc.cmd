@echo off
pushd \\wsl.localhost\Ubuntu-24.04\home\gavin\OperonSI\frontend
node node_modules\typescript\bin\tsc -b %*
popd
