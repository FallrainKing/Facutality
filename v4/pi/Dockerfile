FROM node:24-alpine AS deps
WORKDIR /install
COPY package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund --libc=glibc && npm install --ignore-scripts --no-save --no-audit --no-fund --prefix /runtime node-linux-x64@24.22.3
FROM factuality-api:5
COPY --from=deps /runtime/node_modules/node-linux-x64/bin/node /usr/local/bin/node
COPY --from=deps /install/node_modules /opt/pi/node_modules
RUN cd /opt/pi && node -e "import('@earendil-works/pi-coding-agent').then(m=>console.log(typeof m.createAgentSession))"
