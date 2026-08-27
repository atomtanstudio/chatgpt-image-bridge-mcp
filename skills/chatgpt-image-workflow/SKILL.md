---
name: chatgpt-image-workflow
description: Generate, edit, save, or visually inspect images through ChatGPT Image Bridge, especially when the primary model lacks image input.
---

# ChatGPT image workflow

Use the ChatGPT Image Bridge tools for image generation, editing, placement, and visual inspection.

- Check `imagegen_status` before the first image operation in a session.
- For generation or editing, pass the active project's absolute root as `project_root` whenever it is known. Use the returned `relative_saved_path`; successful files belong under `assets/generated/`.
- A successful generation is usable even when the primary model cannot see image content. Do not reject it or replace it with SVG, canvas, or CSS artwork for that reason.
- When the task requires seeing, critiquing, comparing, transcribing, or verifying a generated image, generation is only the first call: immediately call `analyze_image` with its `job_id` as the second call. For existing images, pass local paths or data URLs instead.
- Treat the analysis as the visual evidence available to the primary model. Preserve its distinctions between visible facts, inference, and uncertainty.
- If a generation returns a running job, retain the `job_id` and poll `get_image_job`; do not start a duplicate unless the prior job failed.
