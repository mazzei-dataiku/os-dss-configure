# Docker Base Image Definitions

Use this guide to build or load DSS base images from local Docker definition JSON files.

## Prepare Files

```bash
python3 dss_configure.py --enable docker
```

This copies missing Docker definitions into `definitions/docker/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/docker
cp -n examples/docker/example-exec-python.json definitions/docker/exec-base-python.json
cp -n examples/docker/example-exec-r.json definitions/docker/exec-base-r.json
cp -n examples/docker/example-exec-slim.json definitions/docker/exec-slim.json
cp -n examples/docker/example-exec-cdn.json definitions/docker/exec-base-cdn.json
cp -n examples/docker/example-spark.json definitions/docker/spark-base.json
cp -n examples/docker/example-api.json definitions/docker/api-base.json
cp -n examples/docker/example-cde.json definitions/docker/cde-base.json
```

## Edit

Edit only the image definitions you plan to build:

```bash
vi definitions/docker/exec-base-python.json
```

Review these values:

| Field | Purpose |
|---|---|
| `type` | DSS base image type, such as execution, Spark, API, or CDE. |
| `with_r` | Whether the image includes R support. |
| `tag` | Output Docker image tag. Placeholders may include DSS version or install ID. |
| `source` | Optional override for `build` or `cdn`; otherwise uses `config.json` Docker defaults. |
| `additional_args` | Optional supported DSS build flags and values. |
| GPU fields | Optional CUDA and XGBoost GPU controls when supported by the installed DSS build command. |

## Apply

Build or load one selected image as the non-root DSS Linux account with Docker access:

```bash
python3 dss_configure.py --build-base-image exec-base-python
```

Repeat only for the image definitions you need.

## Behavior

- `source: build` invokes DSS `dssadmin build-base-image --mode build`.
- `source: cdn` downloads and loads a matching Dataiku archive, then invokes DSS `--mode use`.
- Supported CDN archive variants already include R; use build mode for a truly no-R image.
- The helper validates DSS build flags, Docker server access, image architecture, tag collisions, and the final image tag.
- CDN downloads use HTTPS, atomic cache publication, archive metadata checks, and private caching.
- The command does not create API keys, stop or start DSS, select the image in DSS settings, or run Docker cleanup.

## Requirements and Cautions

- Run on Linux as the DSS data-directory owner, not root.
- Docker must be available to that account; Podman is not supported.
- DSS may authenticate to registries configured in the selected image builder.
- Failures may leave intermediate Docker artifacts, and daemon work can continue after a client timeout.
- Raw build output is not persisted because it can contain credentials; safe diagnostics and verified results are logged.

## Related Files

- Templates: `examples/docker/example-*.json`
- Local definitions: `definitions/docker/`
- Container configuration: `../containers/README.md`
- Spark configuration: `../spark/README.md`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
