FROM node:26-alpine AS base

RUN npm install -g pnpm@12.16.1

WORKDIR /app

COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile


FROM base AS dev

COPY . .
EXPOSE 5173
CMD ["pnpm", "dev", "--host", "0.0.0.0"]


FROM base AS build

COPY . .
RUN pnpm build


FROM nginx:alpine AS prod

COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
