# A Scheduled run's Canvas token is a network secret

A Scheduled run needs Brad's Canvas token to read Canvas and save its report, and that token can read every Course he teaches. In the cloud environment it is stored as a network secret for the Canvas host: it lives outside the run, and Anthropic's proxy adds it to requests for that host only. The run never holds it, so it can't end up in a transcript, a log or a report, and nobody else who uses the environment can read it. The cost is a second sign-in mode in the Canvas client: with `CANVAS_AUTH=proxy` the client sends no `Authorization` header, and a rejected sign-in says to replace the network secret rather than `CANVAS_API_TOKEN`. Without that setting nothing changes, so a missing token on Brad's Mac still gives the usual error. This narrows nothing in ADR 0001 or ADR 0005.

## Considered Options

- **`CANVAS_API_TOKEN` as an environment variable in the cloud environment**: rejected because anyone who uses the environment can read its environment variables, and the run itself sees the token.
- **Running the schedule on Brad's Mac (launchd or cron)**: rejected because the reports should arrive whether or not the Mac is awake, and the cloud run is what ADR 0005 already planned for.
