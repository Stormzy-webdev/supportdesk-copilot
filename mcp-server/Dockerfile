# syntax=docker/dockerfile:1
# Build context is the REPO ROOT (so the image can include db/ for seeding):
#   docker build -f mcp-server/Dockerfile .

# ---- build stage: compile TypeScript ---------------------------------------
FROM node:24-slim AS build
WORKDIR /app/mcp-server
COPY mcp-server/package.json mcp-server/package-lock.json ./
RUN npm ci
COPY mcp-server/tsconfig.json mcp-server/tsconfig.build.json ./
COPY mcp-server/src ./src
RUN npm run build && npm prune --omit=dev

# ---- runtime stage: only compiled JS + production deps ----------------------
FROM node:24-slim
ENV NODE_ENV=production \
    MCP_TRANSPORT=http \
    PORT=3000
WORKDIR /app/mcp-server
COPY --from=build /app/mcp-server/node_modules ./node_modules
COPY --from=build /app/mcp-server/dist ./dist
COPY mcp-server/package.json ./
# SQL files used by `npm run seed` (resolved as ../db from dist/).
COPY db /app/db

# Don't run as root.
USER node
EXPOSE 3000
CMD ["node", "dist/index.js", "--http"]
