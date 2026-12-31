// The driver of the .NET providers: the contract of docs/driver.md as an ASP.NET minimal API. It asserts nothing.

using System.Collections.Concurrent;
using System.Text.Json;
using System.Text.Json.Serialization;
using Driver;

var port = Environment.GetEnvironmentVariable("PORT") is { Length: > 0 } set ? set : "8080";
if (args is ["healthcheck"])
{
    using var probe = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
    using var answer = await probe.GetAsync($"http://127.0.0.1:{port}/v1/health");
    Environment.Exit(answer.IsSuccessStatusCode ? 0 : 1);
}

var builder = WebApplication.CreateSlimBuilder(args);
builder.WebHost.UseUrls($"http://0.0.0.0:{port}");
builder.Logging.SetMinimumLevel(LogLevel.Warning);
var app = builder.Build();

var clients = new ConcurrentDictionary<string, Instance>();
var json = new JsonSerializerOptions(JsonSerializerDefaults.Web)
{
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    NumberHandling = JsonNumberHandling.Strict,
    PropertyNameCaseInsensitive = false,
    UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
    RespectNullableAnnotations = true,
    RespectRequiredConstructorParameters = true,
};
var health = new Health("dotnet", Providers.Known());

async Task<T> Read<T>(HttpRequest request)
{
    try
    {
        return await JsonSerializer.DeserializeAsync<T>(request.Body, json) ?? throw ApiException.Bad("the body must be an object");
    }
    catch (JsonException e)
    {
        throw ApiException.Bad($"the body: {e.Message}");
    }
}

Instance Find(string id) =>
    clients.TryGetValue(id, out var instance) ? instance : throw new ApiException(404, "NOT_FOUND", $"no client {id}", null);

app.Use(async (context, next) =>
{
    try
    {
        await next(context);
    }
    catch (ApiException e)
    {
        context.Response.StatusCode = e.Status;
        await context.Response.WriteAsJsonAsync(new ErrorAnswer(new ErrorBody(e.Code, e.Message, e.Class)), json);
    }
    catch (Exception e)
    {
        context.Response.StatusCode = 500;
        await context.Response.WriteAsJsonAsync(new ErrorAnswer(new ErrorBody("INTERNAL", e.Message, e.GetType().Name)), json);
    }
});

app.MapGet("/v1/health", () => Results.Json(health, json));
app.MapPut("/v1/clients/{id}", async (string id, HttpRequest request) =>
{
    var config = await Read<ClientConfig>(request);
    if (clients.TryRemove(id, out var old))
    {
        await old.CloseAsync();
    }

    clients[id] = await Instance.CreateAsync(id, config);
    return Results.Json(new Created(id, true), json);
});
app.MapDelete("/v1/clients/{id}", async (string id) =>
{
    Find(id);
    if (clients.TryRemove(id, out var old))
    {
        await old.CloseAsync();
    }

    return Results.NoContent();
});
app.MapPost("/v1/clients/{id}/evaluate", async (string id, HttpRequest request) =>
{
    var instance = Find(id);
    return Results.Json(await instance.EvaluateAsync(await Read<Evaluation>(request)), json);
});
app.MapPost("/v1/clients/{id}/track", async (string id, HttpRequest request) =>
{
    var instance = Find(id);
    instance.RequireTracking();
    instance.Track(await Read<Tracking>(request));
    return Results.Json(new Dictionary<string, object>(), json);
});
app.MapPut("/v1/clients/{id}/context", IResult (string id) =>
{
    Find(id);
    throw ApiException.Bad("only a web SDK has a static context");
});
app.MapGet("/v1/clients/{id}/events", async (string id, HttpRequest request) =>
{
    var instance = Find(id);
    int Number(string name) =>
        !request.Query.ContainsKey(name) ? 0
        : int.TryParse(request.Query[name], out var n) && n >= 0 ? n
        : throw ApiException.Bad($"{name} must be a number >= 0");
    return Results.Json(await instance.WaitAsync(Number("after"), Number("waitMs")), json);
});

await app.RunAsync();
