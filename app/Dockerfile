FROM maven:3.9.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
RUN mvn -B -q dependency:go-offline
COPY src src
RUN mvn -B -q package -DskipTests

FROM eclipse-temurin:21-jre-alpine
RUN apk upgrade --no-cache && addgroup -S app && adduser -S app -G app
COPY --from=build /src/target/demo-service-1.0.0.jar /app/demo-service.jar
USER app
HEALTHCHECK NONE
ENTRYPOINT ["java", "-cp", "/app/demo-service.jar", "demo.Main"]
