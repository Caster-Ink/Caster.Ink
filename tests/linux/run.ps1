# Runs the test suite in a Docker Linux container (fake engines, no GPU, no models).
#
#   powershell -File tests\linux\run.ps1                 the whole suite, minus the two files named below
#   powershell -File tests\linux\run.ps1 tests/test_procs_linux.py -q      extra arguments go to pytest
#
# Needs Docker Desktop running; this script does not start it. The first run downloads the image's parts.
# The project folder is mounted read-only. The container can't use more than 3 GB of memory or 512 processes.
# Left out: tests/test_concept_start.py (imports torch), tests/test_tokens.py (needs transformers and the models),
# and one test in tests/test_remover_choice.py that runs the concept engine (imports torch).
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$image = "caster-linux-tests"

$freeGb = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
"Free memory on this computer: {0:N1} GB" -f $freeGb
if ($freeGb -lt 6) {
    Write-Error "Less than 6 GB free: not starting the container. Close programs and run this again."
    exit 2
}

docker build -t $image (Join-Path $root "tests\linux")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# @(...) around the whole if keeps a list: without it, one value comes out as a plain string, and splatting a
# string passes only its first letter (seen 2026-11-17: "file or directory not found: t").
$pytestArgs = @(if ($args.Count) { $args } else { "tests" })
docker run --rm --memory 3g --memory-swap 3g --pids-limit 512 `
    -v "${root}:/src:ro" $image `
    python -m pytest -p no:cacheprovider `
    --ignore=tests/test_concept_start.py --ignore=tests/test_tokens.py `
    --deselect tests/test_remover_choice.py::test_concept_takes_are_checked_with_u2net @pytestArgs
exit $LASTEXITCODE
