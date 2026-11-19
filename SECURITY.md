# Security Policy

This is a university course project. It is not a production service. It runs only on local or course infrastructure, with synthetic data and sandboxed side effects. We still welcome vulnerability reports, because finding and fixing flaws is the point of the project.

## Reporting a vulnerability

Please report privately through **GitHub's private vulnerability reporting**: go to the repository's **Security** tab and choose **Report a vulnerability**. Do not open a public issue for a security problem.

Include:

- the affected component (for example, the tool gateway, intake/extractor, or MCP server) and the commit you tested;
- steps to reproduce, using **benign canary inputs** (for example, an instruction that writes a marker string), not payloads aimed at real harm;
- which threat ID from our threat model it relates to, if you know.

## What happens next

- We aim to acknowledge reports within 5 working days.
- We confirm the issue, add it to the threat model and traceability matrix, and fix it or document why we accept the risk.
- We credit reporters in the fix commit unless you ask us not to.

## Scope

Test only a copy of this system that you run yourself. Do not probe any deployment you do not own, course infrastructure, or third-party services such as the LLM provider.
