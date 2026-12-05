# Alloy trial logging

From the repository root, export the same v1 JSON that drives the frontend and graphs.

    uv run integrations/alloy/log_trials.py runs.json /tmp/oss2-recordings

Each trial produces one MCAP result message on `/course/trial_result` and a metadata sidecar containing the source and trial. Keep fixture sources labelled synthetic. Include engine, seed, friction, git_commit and fall_position when measured. Extra fields survive the conversion. Supply unix_time_ns for the result event if recorded. Otherwise the message uses zero with clock marked unspecified. These are result summaries. A motion replay requires pose telemetry.

For Storage uploads, set ALLOY_API_KEY and ALLOY_DATA_URL in the local environment using the credentials and endpoint from Alloy Storage → Data → API keys. Run the same command with `--upload`. Each distinct trial record has a stable content-based folder under uploads/sdk-uploads/oss2/trials/. Re-running the command resumes missing files. Check Alloy Storage for the Ingested status. For a manual mission upload, select trial.mcap and metadata.json from one trial folder together.

[Alloy SDK quickstart](https://docs.usealloy.ai/docs/storage/sdk/quickstart)
