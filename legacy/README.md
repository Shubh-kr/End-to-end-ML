# 2024 version (kept for history)

This folder holds the original March 2024 code, unchanged except for file names:

- `pipeline_2024.py` (was `pipeline.py`): an Iris classification pipeline.
- `requirements_2024.txt` (was `requirements.txt`).

The same state is in the git history before the rebuild began.

It is not part of the rebuild and is not run, linted or tested. Read as written, it would stop before
training: `self.col_name` and `self.random_state` don't match the attributes set in `__init__`,
`petal_legth` is misspelled, `train_size=0.2` keeps only 20% of rows for training, and calls such as
`os.path.existis`, `pd.DatFrame` and the removed `seaborn` Matplotlib style fail. The requirements file
installs both `jwt` and `PyJWT`, which clash on `import jwt`.

One idea from it carries into the rebuild: every preprocessing step is fit on training rows only.
