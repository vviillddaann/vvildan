# CLAUDE.md

## VPS

- Connect to the VPS with: `ssh hostkey`
- The sudo password is in the local `.env` file (variable `SUDO_PASSWORD`). Never print it or commit it.
- The project on the VPS is located at `/home/bikmetle/vvildan`

## Deploy to VPS

When asked to "deploy" (to the VPS), do this in order:

1. Merge the feature branch into `dev`, and push `dev`.
2. Merge `dev` into `main`, and push `main`.
3. On the VPS (`ssh hostkey`), in `/home/bikmetle/vvildan`:
   - `git pull origin main`
   - restart: `docker compose up -d --build` (use `sudo` with the password from `.env` only if needed)
4. Check `docker compose ps` / `docker compose logs --tail=50` and report the result.
