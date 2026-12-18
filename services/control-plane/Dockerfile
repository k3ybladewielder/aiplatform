FROM oven/bun:1.4.5-slim AS builder
WORKDIR /app
COPY package.json bun.lock ./
RUN bun install --frozen-lockfile --production
COPY tsconfig.json ./
COPY src ./src
RUN bun run build

FROM oven/bun:1.4.5-slim AS runtime
RUN adduser --system --uid 10001 appuser
WORKDIR /app
COPY --from=builder /app/node_modules /app/node_modules
COPY --from=builder /app/dist /app/dist
USER appuser
EXPOSE 3000
CMD ["bun", "run", "dist/index.js"]
