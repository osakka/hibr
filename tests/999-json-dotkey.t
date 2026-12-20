# A key holding a dot is reached by quoting it in the path, as jq does (Gitea #733)
json parse D '{"models":{"m1.5":["low"],"q\"x":1},"a":{"b":2}}'
t := json type D '.models["m1.5"]'; echo "type $t"
t := json type D '.models."m1.5"'; echo "bare $t"
json get D '.models["m1.5"][0]'
n := json len D '.models["m1.5"]'; echo "len $n"
json get D '.models["q\"x"]'
json get D '["a"]["b"]'
json get D .a.b
json keys D .models
json set D '.models["gpt-4.1"]' 5
json set D '.models."o3.mini".x' y
json emit D
t := json type D '.models.m1.5'; echo "unquoted is two keys: [$t]"
# The read verbs take a subscripted target as set does, so a key held in a
# variable needs no quoting of its own in a path
k='m1.5'; t := json type D["models"]["$k"] .; echo "target $t"
n := json len D["models"]["$k"] .; echo "target len $n"
k='q"x'; v := json get D["models"]["$k"] .; echo "target get $v"
json keys D["models"] .
json emit D["a"]
json get D["zz"] . 2> /dev/null || echo "a missing target: $?"
