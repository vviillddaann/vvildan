# CLAUDE.md

## VPS

- Connect to the VPS with: `ssh hostkey`
- The sudo password is in the local `.env` file (variable `SUDO_PASSWORD`). Never print it or commit it.
- The project on the VPS is located at `/home/bikmetle/vvildan`

## Deploy to VPS

When asked to "deploy" (to the VPS), do this in order:

1. Merge the feature branch into `dev`, and push `dev`.
2. Merge `dev` into `main`, and push `main`.
3. Deploy with the fabfile (from the repo root, locally): `uv run fab deploy_front --branch=main`
   - It SSHes to the VPS, runs `git fetch && git reset --hard origin/main` in `/home/bikmetle/vvildan`, then `docker compose down` and `docker compose up -d --build`, and prunes images.
   - Do not deploy by hand on the VPS unless the fabfile fails.
4. Check on the VPS (`ssh hostkey`): `docker compose ps` / `docker compose logs --tail=50`, and report the result.
