```markdown
# Chess360 — Project instructions

- Chess360 is a local-first Python chess analysis and training application.
- All chess engine computation runs on the user's computer. Do not introduce a remote analysis backend.
- Preserve user privacy, PGN compatibility and existing functionality.
- Keep domain logic independent from the UI when practical.
- Before editing, explain the relevant existing code, proposed changes and trade-offs.
- Work on one small, agreed task at a time. Avoid unrelated refactors.
- Explain new Python concepts, dependencies and architectural decisions in Spanish.
- Add meaningful tests and regression fixtures. Run the relevant tests and report actual results.
- Never fabricate test outcomes, game data, engine evaluations or chess rules.
- Use python-chess for legal move validation instead of implementing chess rules again without a specific need.
- Record metric definitions, evaluation perspective and handling of missing data.
- Do not introduce cloud services, mandatory accounts or AI API dependencies without approval.
- Do not commit secrets or user databases. Review dependency and asset licenses.
- Do not push, release, change licenses or perform destructive operations without explicit approval.
- Finish each task by explaining what changed, why, how to verify it and what remains uncertain.
- The maintainer is learning: favor understandable code over unnecessary abstractions.
```