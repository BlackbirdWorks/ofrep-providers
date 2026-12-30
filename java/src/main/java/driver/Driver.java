package driver;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.MapperFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.json.JsonMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.InputStream;
import java.net.InetSocketAddress;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** The driver of the Java providers: the contract of docs/driver.md over the JDK's HTTP server. It asserts nothing. */
public final class Driver {
    static final ObjectMapper JSON = JsonMapper.builder()
            .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .disable(MapperFeature.ALLOW_COERCION_OF_SCALARS)
            .defaultPropertyInclusion(JsonInclude.Value.construct(JsonInclude.Include.NON_NULL, JsonInclude.Include.ALWAYS))
            .build();

    private static final Pattern CLIENT = Pattern.compile("/v1/clients/([^/]+)(/evaluate|/context|/events|/track)?");
    private static final Map<String, Instance> CLIENTS = new ConcurrentHashMap<>();

    record Library(String sdk, String version) {}

    record Provider(String kind, String sdk, String version, Library openfeature) {}

    record Health(String driver, List<Provider> providers) {}

    record ErrorBody(String code, String message, @com.fasterxml.jackson.annotation.JsonProperty("class") String errorClass) {}

    record ErrorAnswer(ErrorBody error) {}

    record Created(String id, boolean ready) {}

    static final class ApiException extends RuntimeException {
        final int status;
        final String code;
        final String errorClass;

        ApiException(int status, String code, String message, String errorClass) {
            super(message);
            this.status = status;
            this.code = code;
            this.errorClass = errorClass;
        }
    }

    static ApiException bad(String message) {
        return new ApiException(400, "BAD_REQUEST", message, null);
    }

    public static void main(String[] args) throws IOException {
        String port = System.getenv("PORT");
        HttpServer server = HttpServer.create(
                new InetSocketAddress(port == null || port.isEmpty() ? 8080 : Integer.parseInt(port)), 0);
        Health health = new Health("java", List.of(
                provider("ofrep", "dev.openfeature.contrib.providers", "ofrep"),
                provider("goff", "dev.openfeature.contrib.providers", "go-feature-flag"),
                provider("goff-inprocess", "dev.openfeature.contrib.providers", "go-feature-flag")));
        server.createContext("/", exchange -> handle(exchange, health));
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
    }

    private static Provider provider(String kind, String group, String artifact) throws IOException {
        Library openfeature = new Library("dev.openfeature:sdk", version("dev.openfeature", "sdk"));
        return new Provider(kind, group + ":" + artifact, version(group, artifact), openfeature);
    }

    private static String version(String group, String artifact) throws IOException {
        Properties properties = new Properties();
        String path = "/META-INF/maven/" + group + "/" + artifact + "/pom.properties";
        try (InputStream in = Driver.class.getResourceAsStream(path)) {
            properties.load(in);
        }
        return properties.getProperty("version");
    }

    static <T> T read(byte[] body, Class<T> type) {
        try {
            T value = JSON.readValue(body, type);
            if (value == null) {
                throw bad("the body must be an object");
            }
            return value;
        } catch (JsonProcessingException e) {
            throw bad("the body: " + e.getOriginalMessage());
        } catch (IOException e) {
            throw bad("the body: " + e.getMessage());
        }
    }

    private static void handle(HttpExchange exchange, Health health) throws IOException {
        int status = 200;
        Object answer;
        try {
            byte[] body = exchange.getRequestBody().readAllBytes();
            String path = exchange.getRequestURI().getPath();
            String method = exchange.getRequestMethod();
            if (method.equals("GET") && path.equals("/v1/health")) {
                answer = health;
            } else {
                Matcher match = CLIENT.matcher(path);
                if (!match.matches()) {
                    throw new ApiException(404, "NOT_FOUND", "no such path", null);
                }
                String id = match.group(1);
                String route = method + " " + (match.group(2) == null ? "" : match.group(2));
                if (route.equals("PUT ")) {
                    Instance.Config config = read(body, Instance.Config.class);
                    remove(id);
                    CLIENTS.put(id, Instance.create(id, config));
                    answer = new Created(id, true);
                } else {
                    Instance instance = CLIENTS.get(id);
                    if (instance == null) {
                        throw new ApiException(404, "NOT_FOUND", "no client " + id, null);
                    }
                    switch (route) {
                        case "DELETE " -> {
                            remove(id);
                            status = 204;
                            answer = null;
                        }
                        case "POST /evaluate" -> answer = instance.evaluate(read(body, Instance.Evaluation.class));
                        case "POST /track" -> {
                            instance.requireTracking();
                            instance.track(read(body, Instance.Tracking.class));
                            answer = Map.of();
                        }
                        case "PUT /context" -> throw bad("only a web SDK has a static context");
                        case "GET /events" -> answer = instance.events(exchange.getRequestURI().getQuery());
                        default -> throw new ApiException(404, "NOT_FOUND", "no such operation", null);
                    }
                }
            }
        } catch (ApiException e) {
            status = e.status;
            answer = new ErrorAnswer(new ErrorBody(e.code, e.getMessage(), e.errorClass));
        } catch (Exception e) {
            status = 500;
            answer = new ErrorAnswer(new ErrorBody("INTERNAL", String.valueOf(e.getMessage()), e.getClass().getName()));
        }
        try (exchange) {
            if (answer == null) {
                exchange.sendResponseHeaders(status, -1);
                return;
            }
            byte[] data = JSON.writeValueAsBytes(answer);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, data.length);
            exchange.getResponseBody().write(data);
        }
    }

    private static void remove(String id) {
        Instance old = CLIENTS.remove(id);
        if (old != null) {
            old.close();
        }
    }
}
