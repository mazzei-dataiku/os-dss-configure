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

## Push configured base images

After building the images you need, configure containers and Spark with the intended image build settings and registry. Then run:

```bash
python3 dss_configure.py --push-base-images
```

The preflight requires at least one complete Kubernetes container or managed Spark-on-Kubernetes execution config in DSS. The execution config must reference a Docker image build config with a registry destination, and its stock DSS base-image tag for the current install ID and version must exist in Docker. Build `exec-base-python` for containers or `spark-base` for Spark when those tags are missing. A custom image or a registry-only tag does not satisfy this local check.

DSS selects the Kubernetes container-execution and Spark-on-Kubernetes base images from its current configuration. The command takes no Docker definition selector. It calls `push_base_images()` once and waits for the DSS future, releases the temporary API key, and then reports completion. If the push fails or waiting is interrupted, check the DSS operation before retrying since a submitted operation may still be running. See the [Dataiku client API](https://developer.dataiku.com/latest/api-reference/python/client.html#dataikuapi.DSSClient.push_base_images).

## Behavior

- `source: build` invokes DSS `dssadmin build-base-image --mode build`.
- `source: cdn` downloads and loads a matching Dataiku archive, then invokes DSS `--mode use`.
- Supported CDN archive variants already include R; use build mode for a truly no-R image.
- The helper validates DSS build flags, Docker server access, image architecture, tag collisions, and the final image tag.
- CDN downloads use HTTPS, atomic cache publication, archive metadata checks, and private caching.
- Before a rebuild, the command removes the exact local output tag and matching local private ECR aliases. Alias matching requires the same repository path and version tag after removing the ECR registry hostname. For an ECR-qualified output, it checks the exact tag and its unqualified counterpart.
- Cleanup preserves tags targeted by other definitions and tags loaded as CDN build inputs. It removes by tag without force or pruning. If Docker rejects a removal, the build stops. If a build fails after cleanup, removed tags are not restored.
- Cleanup acts on the Docker engine only. Remote registry images, containers, and unrelated tags are left in place.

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
