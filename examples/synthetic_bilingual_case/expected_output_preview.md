# Expected Output Preview (Synthetic G04 Walkthrough)

Running the commands in `example_command.md` produces the following outputs inside the output directory:

| Output File | Description |
|---|---|
| `assay_workflow_bilingual.svg` + `assay_workflow_bilingual.png` | Updated figure strictly in `bilingual_zh_en` mode (Chinese bold top, English 86% below) fixing all typos (`Smaple`→`Sample`, `Incubaton`→`Incubation`, `Flourescence`→`Fluorescence`), Unicode symbols (`μ`, `CO₂`, `±`, `°C`, `10⁻⁶`), and long qualifiers while freezing 100% of non-target boxes, icons, arrows, and footer. |
| `label_checklist.json` + `label_checklist.md` | Machine-readable and Markdown before→after audit checklist confirming exact symbol accuracy, qualifier preservation, language lock, and non-overlapping layout. |
| `edit_manifest.json` | SHA-256 provenance manifest binding the source figure, spec, updated figure(s), and checklists. |
| `verification_report.json` | Independent 10/10 (`T1`–`T10`) verification audit report (`overall_status: "PASS"`). |
