FROM sdb-puredata-agent:0.2.0
WORKDIR /workspace
COPY target.wav /workspace/target.wav
COPY submission.pd /workspace/submission.pd
COPY pd_reference.md /workspace/docs/pd_reference.md
RUN mkdir -p /workspace/subpatches
