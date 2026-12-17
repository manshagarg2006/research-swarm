# Example research tasks

Each line is a ready-to-run command. Times are rough and depend on network conditions and whether
`--local-llm` is used.

```bash
# The acceptance task (deep mode, about 15–30 min)
research-swarm research --mode deep --local-llm \
  --topic "Identify emerging AI business models globally, determine which are commercially sustainable, investigate their economics and competitive advantages, and identify which can be replicated in India."

# Quick scan (about 2–5 min)
research-swarm research --mode quick --topic "Evidence on AI copilots and software developer productivity"

# Academic literature review
research-swarm research --mode academic --topic "Retrieval-augmented generation evaluation methods" --formats md,html,docx

# Competitive landscape
research-swarm research --mode competitive --topic "Vertical AI startups in Indian healthcare" --angles "pricing,regulation,distribution"

# Regulatory comparison
research-swarm research --mode regulatory --topic "Rules on automated credit decisions in the EU, US and India"

# Technology assessment, capped budget
research-swarm research --mode technology --topic "Small language models on edge devices" --max-queries 60 --max-documents 15 --max-minutes 15
```

`tasks.yaml` holds the same tasks in machine-readable form.
