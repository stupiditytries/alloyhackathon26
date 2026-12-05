FROM antioch-engine/base
RUN pip install --no-cache-dir mujoco==4.1.0 nodejs-wheel==22.14.0
ENV MUJOCO_GL=disable
ENV PYTHONPATH=/workspace/project
ENV ANTIOCH_PROJECT_DIR=/workspace/project
WORKDIR /workspace/project
