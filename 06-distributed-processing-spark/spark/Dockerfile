FROM apache/spark:3.5.3-python3@sha256:d0f5d63bfbbffdbec08debb4911554ba671a2fa7398374db8db314d80328f576

USER root
RUN python3 -m pip install --no-cache-dir --only-binary=:all: \
    numpy==1.24.4 pandas==2.0.3 pyarrow==16.1.0
USER spark
