FROM node:24-alpine
WORKDIR /srv
ENV NODE_ENV=production COPILOTKIT_TELEMETRY_DISABLED=true DO_NOT_TRACK=1
COPY package*.json ./
RUN npm ci --omit=dev --legacy-peer-deps --ignore-scripts --no-audit --no-fund
COPY --chown=node:node server.mjs ./
USER node
CMD ["node","server.mjs"]
