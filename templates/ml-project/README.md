# ML project template

A training project that runs on MiniBricks from GitHub Actions: every pull request trains on the platform
and gets its metrics as a comment; every merge registers the model, promotes it to `staging`, then to
`production` if it clears the project's metric gate, and rolls the endpoint to it.

```
train.py              entrypoint: reads the job's dataset, trains, logs params, metrics and the model
src/model.py          the model (preprocessing + random forest)
requirements.txt      extra packages on top of the py311-sklearn environment
.github/workflows/    ml-ci.yml
data/                 local copies of datasets (not committed: datasets are versioned on MiniBricks)
```

## Set up

1. Copy this folder into a new repository.
2. In MiniBricks, create a project and upload the training data as a dataset (the default name is `churn`):
   ```sh
   mb login http://<platform>
   mb dataset upload data/churn.csv --name churn -p <project>
   ```
3. Create an API token under **Settings → API tokens** and add it to the repository as the secret
   `MINIBRICKS_TOKEN`.
4. Add repository variables `MINIBRICKS_URL` and `MINIBRICKS_PROJECT`. Optionally `MINIBRICKS_DATASET`,
   `MINIBRICKS_MODEL` and `MINIBRICKS_ENDPOINT` (an existing endpoint to roll on merges).
5. The workflow installs the `mb` CLI from the platform repository. If that repository is private, add a
   read-only token for it as the secret `MINIBRICKS_CLI_TOKEN`, or point the variable `MINIBRICKS_CLI` at
   another pip source.
6. Set the production gate under **Settings → Model promotion** (for example accuracy ≥ 0.8).

## Run it by hand

```sh
mb job submit . --dataset churn --param n_estimators=300 --wait
```
