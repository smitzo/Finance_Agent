FROM node:22-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Local stacks list the bootstrap sign-ins on the sign-in screen; other builds hide them.
ARG VITE_SHOW_DEV_ACCOUNTS=false
ENV VITE_SHOW_DEV_ACCOUNTS=$VITE_SHOW_DEV_ACCOUNTS
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
