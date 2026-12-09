# Build DSS base images

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable docker
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Examples live here. Copy definitions to `definitions/docker/` (entirely Git-ignored). Run builds as the non-root DSS Linux account with Docker access; no DSS API key, sudo, or systemctl operation is used. DSS itself need not be running.

From the toolkit root:

```bash
python3 dss_configure.py --setup  # Review/add the common docker settings first.
mkdir -p definitions/docker
cp -n examples/docker/example-exec-python.json definitions/docker/exec-base-python.json
cp -n examples/docker/example-exec-r.json definitions/docker/exec-base-r.json
# Edit the tags/options in your copies.
python3 dss_configure.py --build-base-image exec-base-python
python3 dss_configure.py --build-base-image exec-base-r
```

These definitions both use DSS type `container-exec`, with distinct tags and explicit R options. Example names follow `dku-<type>-base-<lowercase-install-id>:dss-<version>`. For example:

```text
dku-exec-base-cyavuhql2le4mkj1szriqxlh:dss-15.3.0
dku-exec-base-cyavuhql2le4mkj1szriqxlh-without-r:dss-15.3.0
dku-spark-base-cyavuhql2le4mkj1szriqxlh:dss-15.3.0
```

The R-enabled execution example uses the standard-shaped execution name; the no-R and alternative CDN examples add `-without-r` and `-cdn` respectively to avoid tag collisions. Existing files in `definitions/docker/` are not rewritten by pulling these example changes.


| Example | DSS type | R | Source |
|---|---|---|---|
| `example-exec-python.json` | `container-exec` | Excluded | Explicit `build` |
| `example-exec-r.json` | `container-exec` | Included | Common config default |
| `example-exec-slim.json` | `container-exec` | Excluded | Explicit `build`; custom Python/GPU options |
| `example-exec-cdn.json` | `container-exec` | Included | Explicit `cdn` |
| `example-cde.json` | `cde` | Included | Common config default |
| `example-api.json` | `api-deployer` | Included | Common config default |
| `example-spark.json` | `spark` | Included | Common config default |

For example, to use the Dataiku CDN archive:

```bash
cp -n examples/docker/example-exec-cdn.json definitions/docker/exec-base-cdn.json
python3 dss_configure.py --build-base-image exec-base-cdn
```

`source: build` passes `--mode build` to DSS. DSS builds its base using the stock distribution image from the container registry (for example the AlmaLinux stock base selected by `--distrib almalinux9`). The toolkit does not load a Dataiku archive in this mode.

`source: cdn` downloads the official Dataiku prebuilt archive matching the installed DSS version, distribution, and configured archive variant, validates its Docker-save metadata, then runs `docker load` and DSS with `--mode use`. There is no fallback to another DSS release, variant, source, or architecture. This mode uses a prebuilt Dataiku base instead of building that base from stock AlmaLinux. Archive variants currently supported by this helper contain R, such as `r4-py3.12`; no-R definitions must use `build`. An R-containing upstream image is not claimed to become R-free by passing `--without-r`.

Common `config.json` settings:

```json
"docker": {
  "distribution": "almalinux9",
  "builder": "DOCKER",
  "source": "build",
  "archive_variant": "r4-py3.12",
  "download_dir": null,
  "build_timeout": 7200,
  "download_timeout": 120
}
```

- `distribution`, `builder`, `source`, and `archive_variant` can be overridden in a named JSON definition. Only builder `DOCKER` is supported initially. The explicit build source in the no-R example continues to work if your global default is CDN.
- `download_dir: null` uses `${data_dir}/local/dss_configure/docker/downloads`. A custom value must be an absolute directory owned by the DSS account and not writable by others. Downloads use HTTPS with certificate verification. An optional existing `ca_bundle` override applies to CDN trust too.
- `build_timeout` bounds each build/load client process; `download_timeout` is the download socket timeout, not a total transfer deadline. Local client termination does not guarantee Docker daemon-side work was cancelled. Inspect Docker after a timeout/interruption before retrying.

Every definition requires `type`, `with_r`, and `tag`. Optional GPU fields and a validated `additional_args` token array are supported as described below. No shell command string is accepted. Tags expand `${dss_version}` from `dss-version.json`, `${install_id}` from `install.ini`, and `${install_id_lower}` as its lowercase form. Repository names require lowercase, so the examples use `${install_id_lower}` before the colon. `${install_id}` remains available for tag portions where original casing is wanted; the actual DSS ID is never changed. No shell or environment expansion is performed. Tags must be distinct across your definitions. Existing `local/<name>` paths remain supported by the shared selector resolver, but new files go directly under `definitions/docker/`.

## GPU controls and additional arguments

For custom builds, use explicit GPU fields and a list for options such as Python versions:

```json
{
  "type": "container-exec",
  "source": "build",
  "tag": "dku-exec-base-${install_id_lower}-slim:dss-${dss_version}",
  "with_r": false,
  "with_cuda": false,
  "with_xgboost_gpu_support": false,
  "additional_args": [
    "--without-py36",
    "--without-py38",
    "--without-py39",
    "--with-py312",
    "--with-py311",
    "--with-py310"
  ]
}
```

This example includes Python 3.10/3.11 plus Python 3.12 for the DSS built-in runtime. The supplied DSS 15.3.0 build output shows that disabling Python 3.12 leaves the generated built-in-environment step calling a missing `python3.12` executable. Keep Python 3.12 enabled for that build; installing 3.10/3.11 does not replace the built-in runtime. Choose versions required by your DSS release and code environments. Flag availability is checked against the installed help; incompatible package/runtime combinations can still fail during the actual build. Unspecified Python versions retain DSS defaults. Duplicate/conflicting flags for the same Python version are rejected.

| JSON field | CLI behavior |
|---|---|
| `with_cuda: true` / `false` | `--with-cuda` / `--without-cuda` |
| `cuda_version: "11.8"` | `--cuda-version 11.8`; requires `with_cuda: true` and an advertised version |
| `with_xgboost_gpu_support: false` | `--without-xgboost-gpu-support` |
| `with_xgboost_gpu_support: true` | Requires explicit CUDA enablement; uses DSS's CUDA-enabled XGBoost default (there is no positive CLI flag) |

Omitted GPU fields retain DSS defaults. GPU controls and all additional customization require `source: build`; CDN mode uses the prebuilt image as provided. The existing simple JSON definitions continue to work unchanged.

`additional_args` is an array of **individual argument tokens**, passed directly to `dssadmin`, without shell splitting, variable expansion, or evaluation. Supported options are:

- Python `--with-pyXXX` / `--without-pyXXX` flags advertised by the installed DSS release.
- `--build-from-image`, `--system-packages`, `--http-proxy`, `--https-proxy`, `--no-proxy`, and `--cran-mirror`, each followed by one value.
- `--dockerfile-prepend`, `--dockerfile-append`, and `--copy-to-buildenv SOURCE DEST`. Fragment/copy sources must be existing absolute paths; copy destinations must stay relative to the build context.
- Repeatable `--docker-build-opt` values limited to `--pull`, `--no-cache`, `--progress=auto|plain|tty`, `--network=default|host|none`, and explicit `--build-arg=NAME=value` / `--label=NAME=value` assignments.

For example:

```json
"additional_args": [
  "--with-py311",
  "--without-py39",
  "--system-packages", "htop,postgresql-devel",
  "--dockerfile-append", "/data/dataiku/docker/site-fragment.Dockerfile",
  "--copy-to-buildenv", "/data/dataiku/docker/custom file.txt", "custom file.txt",
  "--docker-build-opt=--no-cache"
]
```

Use `--docker-build-opt=--no-cache` as a single token for option values beginning with `--`. Repeated Docker build options and copy operations are supported. Core type/source/mode/builder/tag, R/GPU flags, target registries, source-image overrides, push/output overrides, and arbitrary commands cannot be injected through the additional list. Select core behavior through its JSON fields; sources remain build/CDN and the builder remains DOCKER. Registry-download/build-push modes and other builders are not introduced by this extension.

Additional option values are redacted in run logs because proxies, mirrors, and build arguments may contain credentials. Their flags and public typed options remain visible. Consult your private definition for the original values when reconstructing a failed command; do not copy `[REDACTED]` placeholders as real values. Raw subprocess output remains private/transient and is not persisted.

The helper checks the installed DSS `build-base-image --help` for the requested flags, verifies a Linux Docker server, and rejects Podman. It validates archive version/tag metadata and CPU architecture **before** loading, then verifies the loaded image references and the final requested image tag/ID/architecture. Downloads go to a private temporary file and are promoted to cache only after validation. Cached archives are revalidated before reuse and retained; a corrupt existing cache file is left untouched and reported. SHA-256 is logged as a local content fingerprint, not a vendor signature/checksum guarantee. No archive files or layers are extracted into the host filesystem.

Builds for one DSS data directory are serialized, and shared-cache downloads/loads are locked. Repeating a build is explicit and may reuse Docker's build cache; the helper does not assume that an existing tag means the requested definition was previously built. The selected output tag can be updated by a successful build; unrelated images/containers are not removed. A failed build may leave intermediate Docker artifacts; there is no rollback or cleanup.

Run logs record commands, stages, exit codes, archive identity, and verified image results. Raw build output is captured only in a private transient file and discarded because registry/package logs may contain credentials. Failures get fixed diagnostic hints; use the logged command interactively for detailed troubleshooting if needed. Builds can take considerably longer than ordinary API tasks.

**No Docker prune, container/image removal, or DSS configuration changes are performed.** The helper does not issue a separate registry login/push command, but `dssadmin` uses the selected DSS image-builder configuration. In the supplied DSS 15.3.0 output, `--mode build --builder-type DOCKER` invokes `build_and_push` with the configured ECR registry. Therefore this command can authenticate to and push to registries through DSS even in build mode. Review the selected image-builder registry settings before running; build mode is not a local-only guarantee. New custom tags must later be selected by the relevant DSS image build configuration. Base images need rebuilding after DSS upgrades; versioned tags help keep releases separate. Automated tests use fake builders. Customer-supplied live output identified the Python 3.12 requirement and configured-registry behavior above; the corrected build still requires validation on the DSS host.

References: [Dataiku image setup](https://doc.dataiku.com/dss/latest/containers/setup-k8s.html), [image customization](https://doc.dataiku.com/dss/latest/containers/custom-base-images.html), [image build configuration concepts](https://doc.dataiku.com/dss/latest/containers/concepts.html).
