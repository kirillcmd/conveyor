FROM node:22-alpine AS assets
WORKDIR /build
RUN npm install --no-save swagger-ui-dist

FROM nginx:alpine AS runtime
COPY --from=assets /build/node_modules/swagger-ui-dist /usr/share/nginx/html/swagger-ui
COPY api/ /usr/share/nginx/html/api/
COPY index.html /usr/share/nginx/html/index.html
COPY nginx-default.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
