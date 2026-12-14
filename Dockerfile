# Official Apify base image with Python 3.12 (https://hub.docker.com/r/apify/actor-python).
FROM apify/actor-python:3.12

USER myuser

# Install dependencies first so Docker can cache this layer between source-only changes.
COPY --chown=myuser:myuser requirements.txt ./
RUN echo "Python version:" \
 && python --version \
 && echo "Installing dependencies:" \
 && pip install --no-cache-dir -r requirements.txt \
 && echo "All installed Python packages:" \
 && pip freeze

# Copy the source code (see .dockerignore for what is excluded).
COPY --chown=myuser:myuser . ./

# Fail the build early on syntax errors.
RUN python3 -m compileall -q src/

CMD ["python3", "-m", "src"]
