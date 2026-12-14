# `_encargo/` — reference material for the frozen QA oracles

This folder is not part of the product. It holds the inputs that the M1 test oracles
read by path: reference evidence from real game sessions, candidate lists and
recertification outputs (for example `recertvu/r1_candidatos.json` or
`r18/recert_C2V3_r18.json`).

The oracles were frozen with these paths inside them, so the folder stays where it is:
moving or renaming it would break `DayZSandbox_dev/qa/tests/` (`test_s_mapa_offline`,
`test_s_mapa_diag`, `test_s3_impl_safety` and others).

Each subfolder (`r7`, `r13`…`r25`, `fix5`…`fix20`, `impl2` and `recertvu`) is one round of
work on a spike, with the brief that started it and what it produced. They are kept as
history; nothing here needs to be edited.
