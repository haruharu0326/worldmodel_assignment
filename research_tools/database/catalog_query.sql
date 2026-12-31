-- Use an explicit run_id for any analysis. Distinct reruns may have identical train_seed.
SELECT r.experiment_id, r.run_id, r.stage, r.train_seed,
       r.original_run_id, r.upstream_run_id, r.conditions ->> 'states' AS states,
       r.provenance -> 'environment' ->> 'python' AS python_version,
       m.name AS metric, m.value
FROM runs AS r
LEFT JOIN metrics AS m USING (run_id)
ORDER BY r.experiment_id, r.run_id, m.name;
